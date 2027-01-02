"""Real synthetic frame extraction tests; creative judgement remains untested."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/roblox-town-director/scripts"
sys.path.insert(0, str(SCRIPTS))
from opening_qc import generate_opening_contact_sheet, MAX_BOUNDARIES, MAX_REVIEW_TIMESTAMPS  # noqa: E402
from visual_qc import VisualQCError  # noqa: E402


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg and FFprobe required")
class OpeningQCTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.directory = Path(cls.tmp.name)
        cls.two_colors = cls.directory / "two colors.mp4"
        cls.single_frame = cls.directory / "single frame.mp4"
        cls.audio_tail = cls.directory / "audio tail.mp4"
        cls.variable_rate = cls.directory / "variable.mp4"
        cls.non_square_pixels = cls.directory / "non-square-pixel.mp4"
        subprocess.run(
            ["ffmpeg", "-nostdin", "-y", "-v", "error",
             "-f", "lavfi", "-i", "color=c=red:size=64x96:rate=10:duration=1.5",
             "-f", "lavfi", "-i", "color=c=blue:size=64x96:rate=10:duration=2",
             "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[out]",
             "-map", "[out]", "-c:v", "libx264", str(cls.two_colors)],
            stdin=subprocess.DEVNULL, check=True, capture_output=True, timeout=30,
        )
        subprocess.run(
            ["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi",
             "-i", "color=c=green:size=64x96:rate=5", "-frames:v", "1",
             "-c:v", "libx264", str(cls.single_frame)],
            stdin=subprocess.DEVNULL, check=True, capture_output=True, timeout=30,
        )
        subprocess.run(
            ["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi",
             "-i", "color=c=red:size=64x96:rate=10:duration=0.5",
             "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=2",
             "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-c:a", "aac",
             str(cls.audio_tail)],
            stdin=subprocess.DEVNULL, check=True, capture_output=True, timeout=30,
        )

        subprocess.run(
            ["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi",
             "-i", "testsrc2=size=64x96:rate=10:duration=2",
             "-vf", "select=not(mod(n\\,3))", "-fps_mode", "passthrough",
             "-c:v", "libx264", str(cls.variable_rate)],
            stdin=subprocess.DEVNULL, check=True, capture_output=True, timeout=30,
        )

        subprocess.run(
            ["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi",
             "-i", "color=c=green:size=100x100:rate=5:duration=0.2",
             "-vf", "setsar=2/1", "-c:v", "libx264", str(cls.non_square_pixels)],
            stdin=subprocess.DEVNULL, check=True, capture_output=True, timeout=30,
        )

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_real_frames_show_opening_and_both_cut_sides(self):
        out = self.directory / "opening sheet.png"
        result = generate_opening_contact_sheet(
            self.two_colors, out, shot_boundaries=[1.5], boundary_window_sec=0.15,
            thumb_width=96, columns=3,
        )
        opening = [s for s in result["samples"] if s["kind"] == "opening"]
        self.assertEqual([s["requested_sec"] for s in opening], [0, 0.5, 1, 2, 3])
        self.assertEqual([s["sampled_sec"] for s in opening], [0, 0.5, 1, 2, 3])
        before, after = result["samples"][-2:]
        self.assertAlmostEqual(before["requested_sec"], 1.35)
        self.assertAlmostEqual(after["requested_sec"], 1.65)
        self.assertEqual((before["sampled_sec"], after["sampled_sec"]), (1.3, 1.7))
        self.assertEqual(result["frame_count"], 7)
        self.assertTrue(result["requires_human_or_multimodal_inspection"])
        self.assertEqual(result["semantic_review_status"], "not_performed")

        with Image.open(out) as img:
            self.assertEqual(img.size, (result["sheet_width"], result["sheet_height"]))
            def center_color(sample):
                r, c = divmod(sample["tile"] - 1, 3)
                return img.getpixel((10 + c * 106 + 48, 10 + r * 230 + 96))
            red = center_color(before)
            blue = center_color(after)
            self.assertGreater(red[0], red[2] + 100)
            self.assertGreater(blue[2], blue[0] + 100)

    def test_single_frame_clamps_and_deduplicates_all_requests(self):
        report = generate_opening_contact_sheet(
            self.single_frame, self.directory / "short.png", shot_boundaries=[0, 0, 2],
        )
        self.assertEqual(report["frame_count"], 1)
        self.assertEqual(len(report["samples"]), 9)
        self.assertEqual({s["sampled_sec"] for s in report["samples"]}, {0})
        self.assertEqual({s["tile"] for s in report["samples"]}, {1})
        self.assertFalse(report["samples"][0]["clamped"])
        self.assertTrue(all(s["clamped"] for s in report["samples"][1:]))

    def test_optional_late_payoff_review_allocates_actual_frame_and_deduplicates(self):
        out = self.directory / "payoff.png"
        report = generate_opening_contact_sheet(
            self.two_colors, out, shot_boundaries=[1.5],
            review_timestamps=[3.35, 3, 3.35],
        )
        review = [s for s in report["samples"] if s["kind"] == "review"]
        self.assertEqual([s["requested_sec"] for s in review], [3, 3.35])
        self.assertEqual([s["sampled_sec"] for s in review], [3, 3.4])
        self.assertEqual(review[0]["tile"], report["samples"][4]["tile"])
        self.assertEqual(report["frame_count"], 8)
        self.assertFalse(review[1]["clamped"])
        with Image.open(out) as img:
            r, c = divmod(review[1]["tile"] - 1, 3)
            tile_color = img.getpixel((10 + c * 250 + 120, 10 + r * 518 + 240))
            self.assertGreater(tile_color[2], tile_color[0] + 100)
        short = generate_opening_contact_sheet(
            self.single_frame, self.directory / "payoff-short.png", review_timestamps=[1, 3],
        )
        self.assertEqual(short["frame_count"], 1)
        self.assertEqual([s["clamped"] for s in short["samples"][-2:]], [True, True])
        self.assertEqual([s["sampled_sec"] for s in short["samples"][-2:]], [0, 0])
        with self.assertRaises(VisualQCError):
            generate_opening_contact_sheet(self.two_colors, out, review_timestamps=[1] * (MAX_REVIEW_TIMESTAMPS + 1))
        for bad in ([True], [-1], [float("inf")]):
            with self.assertRaises(VisualQCError):
                generate_opening_contact_sheet(self.two_colors, out, review_timestamps=bad)

    def test_video_ending_before_container_is_clamped_to_decoded_frame(self):
        report = generate_opening_contact_sheet(self.audio_tail, self.directory / "tail.png")
        self.assertGreaterEqual(report["container_duration_sec"], 2)
        self.assertEqual(report["last_decoded_frame_sec"], 0.4)
        self.assertEqual([s["sampled_sec"] for s in report["samples"]], [0, 0.4, 0.4, 0.4, 0.4])
        self.assertEqual(report["frame_count"], 2)

    def test_variable_frame_timestamps_not_average_fps(self):
        report = generate_opening_contact_sheet(
            self.variable_rate, self.directory / "variable.png", shot_boundaries=[0.8],
        )
        self.assertEqual([s["sampled_sec"] for s in report["samples"][:5]], [0, 0.6, 1.2, 1.8, 1.8])
        self.assertEqual([s["sampled_sec"] for s in report["samples"][-2:]], [0.6, 1.2])
        self.assertEqual(report["frame_count"], 4)
        self.assertFalse(report["samples"][1]["clamped"])
        self.assertTrue(report["samples"][3]["clamped"])

    def test_non_square_pixels_preserve_display_aspect_in_png(self):
        out = self.directory / "display-aspect.png"
        report = generate_opening_contact_sheet(
            self.non_square_pixels, out, thumb_width=96,
        )
        self.assertEqual(report["frame_count"], 1)
        with Image.open(out) as sheet:
            # 100x100 coded at SAR 2:1 must occupy a 96x48 region, centred
            # in the 96x192 image area (top padding 10).
            green_rows = []
            for y in range(10, 10 + 192):
                red, green, blue = sheet.getpixel((10 + 48, y))
                if green > red + 40 and green > blue + 40:
                    green_rows.append(y)
            self.assertEqual(green_rows, list(range(10 + 72, 10 + 72 + 48)))

    def test_invalid_inputs_fail_without_overwriting_output_or_video(self):
        output = self.directory / "preserved.png"
        output.write_bytes(b"preserve")
        for bad in ([float("nan")], [-1], [True], [1] * (MAX_BOUNDARIES + 1), "1.2"):
            with self.subTest(boundaries=bad), self.assertRaises(VisualQCError):
                generate_opening_contact_sheet(self.two_colors, output, shot_boundaries=bad)
        for kwargs in ({"boundary_window_sec": 0}, {"timeout_sec": float("inf")},
                       {"thumb_width": True}, {"columns": 0}):
            with self.subTest(kwargs=kwargs), self.assertRaises(VisualQCError):
                generate_opening_contact_sheet(self.two_colors, output, **kwargs)
        with self.assertRaises(VisualQCError):
            generate_opening_contact_sheet(self.directory / "missing.mp4", output)
        corrupt = self.directory / "corrupt.mp4"
        corrupt.write_bytes(b"not a video")
        with self.assertRaises(VisualQCError):
            generate_opening_contact_sheet(corrupt, output)
        self.assertEqual(output.read_bytes(), b"preserve")
        actual_source = self.two_colors.read_bytes()
        alias = self.directory / "source-alias.png"
        alias.hardlink_to(self.two_colors)
        with self.assertRaisesRegex(VisualQCError, "overwrite"):
            generate_opening_contact_sheet(self.two_colors, alias)
        self.assertEqual(self.two_colors.read_bytes(), actual_source)

    def test_decimal_boundary_precision_and_atomic_image_failure(self):
        out = self.directory / "decimal.png"
        report = generate_opening_contact_sheet(
            self.two_colors, out, shot_boundaries=[0.3], boundary_window_sec=0.2,
        )
        self.assertEqual(report["samples"][-2]["requested_sec"], 0.1)
        self.assertEqual(report["samples"][-2]["sampled_sec"], 0.1)
        self.assertEqual(report["samples"][-1]["sampled_sec"], 0.5)
        original = out.read_bytes()
        before = set(self.directory.iterdir())
        with patch.object(Image.Image, "save", side_effect=OSError("synthetic write error")):
            with self.assertRaisesRegex(VisualQCError, "Cannot write contact sheet"):
                generate_opening_contact_sheet(self.single_frame, out)
        self.assertEqual(out.read_bytes(), original)
        self.assertEqual(set(self.directory.iterdir()), before)

    def test_cli_reports_json_and_reports_errors(self):
        script = SCRIPTS / "opening_qc.py"
        result = subprocess.run(
            [sys.executable, "-B", str(script), str(self.single_frame),
             str(self.directory / "cli.png"), "--boundary", "2", "--sample", "3"],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30, check=True,
        )
        self.assertEqual(json.loads(result.stdout)["frame_count"], 1)
        self.assertEqual(json.loads(result.stdout)["samples"][-1]["kind"], "review")
        error = subprocess.run(
            [sys.executable, "-B", str(script), str(self.directory / "missing.mp4"),
             str(self.directory / "cli.png")],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30,
        )
        self.assertNotEqual(error.returncode, 0)
        self.assertIn("existing local file", error.stderr)


if __name__ == "__main__":
    unittest.main()
