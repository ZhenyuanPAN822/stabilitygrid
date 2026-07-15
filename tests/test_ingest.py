from __future__ import annotations

import unittest

from domain.ingest import parse_bundle, parse_scenario
from tests._helpers import fixture


class IngestTests(unittest.TestCase):
    def test_all_realistic_fixtures_parse_to_canonical_networks(self) -> None:
        names = [
            "regional_bank_web", "digital_deposit_run", "repo_market_freeze",
            "insurer_bank_loop", "resilient_diversified_core",
        ]
        for name in names:
            with self.subTest(name=name):
                source = fixture(name)
                imported = parse_bundle(source["institutionsCsv"], source["exposuresCsv"], source["scenario"])
                self.assertGreaterEqual(len(imported["institutions"]), 5)
                self.assertGreaterEqual(len(imported["exposures"]), 10)
                self.assertIn(imported["quality"]["confidence"], {"medium", "high"})

    def test_unknown_exposure_node_is_rejected(self) -> None:
        source = fixture("regional_bank_web")
        broken = source["exposuresCsv"].replace("MET,ARC", "GHOST,ARC", 1)
        with self.assertRaisesRegex(ValueError, "unknown institution"):
            parse_bundle(source["institutionsCsv"], broken, source["scenario"])

    def test_scenario_bounds_and_unknown_fields_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "between"):
            parse_scenario({"deposit_runoff_rate": 1.5})
        with self.assertRaisesRegex(ValueError, "unknown fields"):
            parse_scenario({"magic_probability": 0.5})
        with self.assertRaisesRegex(ValueError, "finite"):
            parse_scenario({"default_capital_ratio": float("nan")})


if __name__ == "__main__":
    unittest.main()
