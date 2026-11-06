"""Shared test builders (test-only code lives under tests/)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from dvdup.models import Recipe

FIXTURES = Path(__file__).parent / "fixtures"
PUBLIC_TITLES = FIXTURES / "titles"
PRIVATE_TITLES = FIXTURES / "_private" / "titles"
DISCS = FIXTURES / "discs"

EVIDENCE: dict[str, Any] = {
    "flag_interlaced_percent": 100.0,
    "flag_rff_percent": 0.0,
    "flag_tff_percent": 100.0,
    "interlaced_percent": 99.0,
    "repeated_percent": 21.0,
    "field_order_consistency": 1.0,
    "interlaced_segments": [],
    "residual_percent": 0.0,
    "residual_segments": [],
    "combed_run_length_histogram": {},
    "duplicate_period_score": 0.8,
    "near_duplicate_percent": 20.0,
    "detected_pattern": "3:2",
    "thresholds_version": "test",
    "video_sourced_percent": 0.0,
}


def recipe_dict(**overrides: Any) -> dict[str, Any]:
    """A valid `ivtc` recipe as a dict; `overrides` are dotted paths -> values."""
    d: dict[str, Any] = {
        "schema": 1,
        "disc_id": "0123456789abcdef",
        "title": 1,
        "source": {
            "path": "source.mkv",
            "resolution": [720, 480],
            "par": "8:9",
            "dar": "4:3",
            "stream_fps": "30000/1001",
            "standard": "ntsc",
            "duration_s": 10.0,
            "frames_rff": 300,
            "frames_coded": 300,
            "first_pts_ms": 0.0,
        },
        "cadence": {
            "kind": "hard_telecine",
            "field_order": "tff",
            "confidence": 0.9,
            "reason": "test",
            "evidence": copy.deepcopy(EVIDENCE),
            "override": False,
        },
        "plan": {
            "action": "ivtc",
            "output_fps": "24000/1001",
            "rff": True,
            "letterbox_crop": False,
            "crop": [0, 0, 0, 0],
            "target": [1440, 1080],
            "resizer": "spline36",
            "sharpen": 0.0,
            "cleanup": [],
        },
        "encode": {},
        "tracks": {
            "audio": [{"id": 1, "codec": "AC-3", "lang": "en", "name": "Stereo", "default": True,
                       "copy": True}],
            "subtitles": [],
            "chapters": True,
        },
        "output_name": "Test Title",
    }
    for dotted, value in overrides.items():
        node = d
        *parents, last = dotted.split(".")
        for p in parents:
            node = node[p]
        node[last] = value
    return d


def make_recipe(**overrides: Any) -> Recipe:
    return Recipe.model_validate(recipe_dict(**overrides))


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


SLUGS = ["deinterlaced_telecine-a", "hard_telecine-a", "hard_telecine-b", "interlaced-a",
         "mixed-a", "progressive-a", "soft_telecine-a"]


def summary_evidence(slug: str) -> tuple[dict[str, Any], str, int]:
    """(evidence dict, dominant order, pass-2 frames) of a public fixture summary."""
    s = read_json(PUBLIC_TITLES / slug / "summary.json")
    return s["evidence"], s["field_order"]["dominant"], s["frames"]["pass2"]
