#!/usr/bin/env python3
"""Offline, descriptive comparison of an explicitly selected reel cohort.

This does not scrape platforms, infer retention, predict virality, or evaluate
the creative quality of a video. Evidence and metrics are supplied by the user.
"""
from __future__ import annotations

import argparse
from datetime import date
import json
import math
from pathlib import Path
from statistics import median
from urllib.parse import urlsplit

EVIDENCE = {"thumbnail", "metadata", "transcript", "full_playback"}
GROUP_FIELDS = ("platform", "creator", "format", "purpose", "series")
UNKNOWN = {"unknown", "not known", "not observed", "n/a", "none", "null"}


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value


def _integer(value, field, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError(f"{field} must be an integer >= {minimum}")
    return value


def _date(value, field):
    try:
        parsed = date.fromisoformat(_text(value, field))
        if parsed.isoformat() == value:
            return parsed
    except ValueError:
        pass
    raise ValueError(f"{field} must be a YYYY-MM-DD date")


def _boolean(value, field, nullable=False):
    if type(value) is not bool and not (nullable and value is None):
        raise ValueError(f"{field} must be boolean" + (" or null" if nullable else ""))
    return value


def _number(value, field):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError(f"{field} must be a finite non-negative number")
    return value


def _url(value):
    value = _text(value, "source_url")
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("source_url cannot contain whitespace or control characters")
    parsed = urlsplit(value)
    try:
        parsed.port
    except ValueError as error:
        raise ValueError("source_url has invalid port") from error
    if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or parsed.password is not None:
        raise ValueError("source_url must be an absolute HTTPS URL without credentials")
    return value


def analyze(document):
    if not isinstance(document, dict) or type(document.get("schema_version")) is not int or document["schema_version"] != 1:
        raise ValueError("schema_version must be 1")
    cohort = document.get("cohort")
    posts = document.get("posts")
    if not isinstance(cohort, dict) or not isinstance(posts, list):
        raise ValueError("cohort must be an object and posts must be an array")
    for field in GROUP_FIELDS:
        if _text(cohort.get(field), f"cohort.{field}").strip().casefold() in UNKNOWN:
            raise ValueError(f"cohort.{field} cannot be unknown")
    observed = _date(cohort.get("observed_on"), "cohort.observed_on")
    lower = _integer(cohort.get("min_age_days"), "min_age_days")
    upper = _integer(cohort.get("max_age_days"), "max_age_days", lower)
    minimum = _integer(cohort.get("min_posts"), "min_posts", 5)
    eligible = []
    excluded = []
    seen = set()
    seen_ids = set()
    for idx, post in enumerate(posts):
        if not isinstance(post, dict):
            raise ValueError(f"posts[{idx}] must be an object")
        url = _url(post.get("source_url"))
        if url in seen:
            raise ValueError(f"duplicate source_url: {url}")
        seen.add(url)
        for field in GROUP_FIELDS:
            _text(post.get(field), field)
        post_id = _text(post.get("post_id"), "post_id")
        if any(c.isspace() for c in post_id) or post_id.casefold() in UNKNOWN:
            raise ValueError("post_id must be the stable platform post ID, not an unknown value")
        identity = (post["platform"].strip().casefold(), post_id)
        if identity in seen_ids:
            raise ValueError(f"duplicate platform post_id: {post_id}")
        seen_ids.add(identity)
        recorded_date = _date(post.get("observed_on"), "observed_on")
        published = post.get("published_on")
        published = _date(published, "published_on") if published is not None else None
        age = (recorded_date - published).days if published else None
        if age is not None and age < 0:
            raise ValueError("published_on cannot be later than observed_on")
        views = post.get("views")
        if views is not None:
            _integer(views, "views")
            if views > 10**15:
                raise ValueError("views exceeds supported count range")
        rounded = _boolean(post.get("views_rounded"), "views_rounded", nullable=True)
        pinned = _boolean(post.get("pinned"), "pinned", nullable=True)
        duration = post.get("duration_seconds")
        if duration is not None:
            _number(duration, "duration_seconds")
            if duration <= 0:
                raise ValueError("duration_seconds must be positive")
        evidence = post.get("evidence")
        if not isinstance(evidence, str) or evidence not in EVIDENCE:
            raise ValueError("unknown evidence tier")
        for field in ("observations", "hypotheses", "unknowns"):
            values = post.get(field)
            if not isinstance(values, list) or any(not isinstance(x, str) or not x.strip() for x in values):
                raise ValueError(f"{field} must be a list of non-empty strings")
        beats = post.get("timecoded_beats")
        if not isinstance(beats, list):
            raise ValueError("timecoded_beats must be a list")
        if beats and evidence not in {"transcript", "full_playback"}:
            raise ValueError("timecoded beats require transcript or full playback evidence")
        if beats and duration is None:
            raise ValueError("timecoded beats require a known duration")
        previous = 0.0
        for beat in beats:
            if not isinstance(beat, dict):
                raise ValueError("timecoded beat must be an object")
            start = _number(beat.get("start_seconds"), "start_seconds")
            end = _number(beat.get("end_seconds"), "end_seconds")
            if start < previous or end <= start or (duration is not None and end > duration):
                raise ValueError("timecoded beats must be ordered, non-overlapping and within duration")
            _text(beat.get("observation"), "observation")
            previous = end

        reasons = []
        for field in GROUP_FIELDS:
            if post[field].strip().casefold() in UNKNOWN:
                reasons.append(f"unknown_{field}")
            elif post[field].strip().casefold() != cohort[field].strip().casefold():
                reasons.append(f"different_{field}")
        if recorded_date != observed:
            reasons.append("different_observation_date")
        if age is None:
            reasons.append("unknown_publish_date")
        elif not lower <= age <= upper:
            reasons.append("outside_age_window")
        if pinned is not False:
            reasons.append("pinned_or_unknown")
        if views is None or rounded is None:
            reasons.append("unknown_view_measurement")
        if reasons:
            excluded.append({"source_url": url, "reasons": reasons})
        else:
            eligible.append({"source_url": url, "post_id": post_id, "views": views, "views_rounded": rounded, "age_days": age})

    report = {
        "cohort": cohort,
        "eligible_count": len(eligible),
        "excluded": excluded,
        "status": "insufficient_comparable_posts" if len(eligible) < minimum else "descriptive_comparison",
        "median_views": None,
        "higher_view_examples": [],
        "lower_view_examples": [],
        "warnings": [
            "Views are not retention, and descriptive comparisons do not establish causation.",
            "Only the supplied sample is measured; this is not an account-wide ranking.",
            "Duration, distribution and creative differences can still confound matched observations.",
        ],
    }
    if len(eligible) >= minimum:
        ordered = sorted(eligible, key=lambda post: (post["views"], post["source_url"]))
        midpoint = median(post["views"] for post in ordered)
        report["median_views"] = midpoint
        for post in ordered:
            post["relative_to_median"] = round(post["views"] / midpoint, 3) if midpoint else None
        report["lower_view_examples"] = [p for p in ordered if p["views"] < midpoint][:3]
        report["higher_view_examples"] = [p for p in reversed(ordered) if p["views"] > midpoint][:3]
        if any(post["views_rounded"] for post in ordered):
            report["warnings"].append("Rounded display counts make the comparisons approximate.")
        if not midpoint:
            report["warnings"].append("Zero median: ratios are undefined.")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    args = parser.parse_args(argv)
    try:
        data = json.loads(args.ledger.read_text(encoding="utf-8"))
        print(json.dumps(analyze(data), ensure_ascii=False, indent=2))
    except (OSError, ValueError, TypeError, OverflowError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
