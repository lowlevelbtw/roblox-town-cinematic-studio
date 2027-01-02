"""Synthetic fixtures only: public analytics and video playback are not tested."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/roblox-town-director"
sys.path.insert(0, str(SKILL / "scripts"))
from reel_review import analyze  # noqa: E402


class ReelReviewTests(unittest.TestCase):
    def fixture(self):
        data = json.loads((SKILL / "templates/reel-review-template.json").read_text())
        base = data["posts"][0]
        data["posts"] = [
            dict(base, source_url=f"https://example.invalid/{i}", post_id=f"post-{i}", published_on="2026-12-24",
                 views=views, views_rounded=False, pinned=False)
            for i, views in enumerate([10, 20, 30, 40, 50])
        ]
        return data

    def test_template_declines_to_rank_unknown_sample(self):
        report = analyze(json.loads((SKILL / "templates/reel-review-template.json").read_text()))
        self.assertEqual(report["status"], "insufficient_comparable_posts")
        self.assertIsNone(report["median_views"])
        self.assertIn("unknown_publish_date", report["excluded"][0]["reasons"])

    def test_five_comparable_posts(self):
        data = self.fixture()
        original = copy.deepcopy(data)
        report = analyze(data)
        self.assertEqual(report["eligible_count"], 5)
        self.assertEqual(report["median_views"], 30)
        self.assertEqual([r["views"] for r in report["higher_view_examples"]], [50, 40])
        self.assertEqual([r["views"] for r in report["lower_view_examples"]], [10, 20])
        self.assertEqual(report["higher_view_examples"][0]["relative_to_median"], 1.667)
        self.assertEqual(data, original)

    def test_age_platform_purpose_pin_and_rounded_unknown_are_excluded(self):
        data = self.fixture()
        updates = [
            {"published_on": "2027-01-01"}, {"platform": "instagram"},
            {"purpose": "promo"}, {"pinned": True}, {"pinned": None},
            {"views_rounded": None}, {"series": "part_two"}, {"creator": "other"},
            {"format": "long"}, {"observed_on": "2027-01-03"}, {"purpose": "unknown"},
        ]
        for idx, updated in enumerate(updates):
            data["posts"].append(dict(data["posts"][0], source_url=f"https://example.invalid/x{idx}", post_id=f"post-x{idx}", **updated))
        report = analyze(data)
        self.assertEqual(report["eligible_count"], 5)
        self.assertEqual(len(report["excluded"]), len(updates))
        self.assertEqual(report["median_views"], 30)

    def test_rounded_and_zero_median(self):
        data = self.fixture()
        for post in data["posts"]:
            post["views_rounded"] = True
            post["views"] = 0
        data["posts"][-1]["views"] = 20
        report = analyze(data)
        self.assertEqual(report["median_views"], 0)
        self.assertIsNone(report["higher_view_examples"][0]["relative_to_median"])
        self.assertIn("Rounded display counts", " ".join(report["warnings"]))

    def test_duplicate_source_and_invalid_measurement(self):
        data = self.fixture()
        data["posts"].append(copy.deepcopy(data["posts"][0]))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            analyze(data)
        for invalid in (True, -1, 2.5, "100"):
            data = self.fixture()
            data["posts"][0]["views"] = invalid
            with self.assertRaisesRegex(ValueError, "views"):
                analyze(data)

    def test_identity_deduplicates_alternate_links_and_unknown_cohort_fails(self):
        data = self.fixture()
        data["posts"].append(dict(data["posts"][0], source_url="https://example.invalid/alias"))
        with self.assertRaisesRegex(ValueError, "duplicate platform post_id"):
            analyze(data)
        data = self.fixture()
        data["cohort"]["purpose"] = " Unknown "
        with self.assertRaisesRegex(ValueError, "cannot be unknown"):
            analyze(data)

    def test_timecodes_are_evidence_gated_and_ordered(self):
        data = self.fixture()
        beat = {"start_seconds": 0, "end_seconds": 1, "observation": "The subject turns."}
        data["posts"][0]["timecoded_beats"] = [beat]
        with self.assertRaisesRegex(ValueError, "require transcript"):
            analyze(data)
        data["posts"][0].update(evidence="transcript")
        with self.assertRaisesRegex(ValueError, "known duration"):
            analyze(data)
        data["posts"][0].update(evidence="full_playback", duration_seconds=5)
        self.assertEqual(analyze(data)["eligible_count"], 5)
        data["posts"][0]["timecoded_beats"].append(dict(beat, start_seconds=0.5, end_seconds=2))
        with self.assertRaisesRegex(ValueError, "non-overlapping"):
            analyze(data)

    def test_invalid_url_and_evidence_type_rejected(self):
        for url in ("https://example.invalid:BAD/", "https://example.invalid/a\nb", "http://example.invalid", "https://user@example.invalid", "https://:@example.invalid/"):
            data = self.fixture()
            data["posts"][0]["source_url"] = url
            with self.assertRaisesRegex(ValueError, "source_url"):
                analyze(data)
        data = self.fixture()
        data["posts"][0]["evidence"] = []
        with self.assertRaisesRegex(ValueError, "evidence tier"):
            analyze(data)

    def test_cli_valid_template(self):
        result = subprocess.run(
            [sys.executable, str(SKILL / "scripts/reel_review.py"), str(SKILL / "templates/reel-review-template.json")],
            capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL,
        )
        self.assertEqual(json.loads(result.stdout)["eligible_count"], 0)


if __name__ == "__main__":
    unittest.main()
