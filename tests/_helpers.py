from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict


ROOT = Path(__file__).resolve().parents[1]


def fixture(name: str) -> Dict[str, Any]:
    directory = ROOT / "fixtures" / name
    return {
        "institutionsCsv": (directory / "institutions.csv").read_text(encoding="utf-8"),
        "exposuresCsv": (directory / "exposures.csv").read_text(encoding="utf-8"),
        "scenario": json.loads((directory / "scenario.json").read_text(encoding="utf-8")),
    }
