from __future__ import annotations

import unittest

from domain.engine import run_analysis, simulate
from domain.ingest import parse_bundle
from domain.reverse import reverse_stress
from tests._helpers import fixture


class EngineTests(unittest.TestCase):
    def analyze(self, name: str):
        source = fixture(name)
        imported = parse_bundle(source["institutionsCsv"], source["exposuresCsv"], source["scenario"])
        return run_analysis(imported)

    def test_regional_shock_runs_iterative_credit_and_fire_sale_channels(self) -> None:
        analysis = self.analyze("regional_bank_web")
        system = analysis["result"]["system"]
        self.assertGreaterEqual(system["default_count"], 1)
        self.assertGreater(system["counterparty_loss"], 0)
        self.assertGreater(system["fire_sale_loss"], 0)
        self.assertGreater(system["loss_amplification"], 1)
        self.assertTrue(any(event["kind"] == "counterparty_loss" for event in analysis["result"]["cascade"]["timeline"]))

    def test_reverse_stress_bisection_brackets_first_breach(self) -> None:
        analysis = self.analyze("resilient_diversified_core")
        reverse = analysis["reverse_stress"]
        self.assertTrue(reverse["found"])
        self.assertLess(reverse["last_safe"]["severity"], reverse["first_breach"]["severity"])
        self.assertLess(reverse["precision"], 0.00001)
        self.assertEqual(analysis["result"]["system"]["default_count"], 0)

    def test_zero_severity_preserves_capital_and_has_no_outflows(self) -> None:
        source = fixture("digital_deposit_run")
        imported = parse_bundle(source["institutionsCsv"], source["exposuresCsv"], source["scenario"])
        scenario = dict(imported["scenario"])
        scenario["severity"] = 0.0
        result = simulate(imported["institutions"], imported["exposures"], scenario)
        self.assertEqual(result["system"]["default_count"], 0)
        self.assertAlmostEqual(result["system"]["total_loss"], 0.0)
        self.assertAlmostEqual(result["system"]["deposit_outflow"], 0.0)
        self.assertAlmostEqual(result["system"]["funding_outflow"], 0.0)

    def test_network_metrics_and_action_outputs_remain_structured(self) -> None:
        analysis = self.analyze("repo_market_freeze")
        network = analysis["result"]["network"]
        self.assertGreater(network["density"], 0)
        self.assertGreaterEqual(network["largest_scc_size"], 2)
        self.assertGreaterEqual(len(network["critical_nodes"]), 3)
        action = analysis["system_action_plan"]["actions"][0]
        self.assertTrue({"owner", "trigger", "next_step", "reversal_condition"}.issubset(action))
        self.assertIn(analysis["decision_record"]["decision"], {"ACTIVATE", "PRE-POSITION", "MONITOR"})

    def test_simulation_is_invariant_to_institution_and_exposure_row_order(self) -> None:
        source = fixture("regional_bank_web")
        imported = parse_bundle(source["institutionsCsv"], source["exposuresCsv"], source["scenario"])
        original = simulate(imported["institutions"], imported["exposures"], imported["scenario"])
        reordered = simulate(list(reversed(imported["institutions"])), list(reversed(imported["exposures"])), imported["scenario"])
        self.assertEqual(original, reordered)
        self.assertTrue(original["system"]["fire_sale_solver_converged"])

    def test_reverse_stress_finds_interior_breach_when_upper_bound_is_safe(self) -> None:
        source = fixture("insurer_bank_loop")
        imported = parse_bundle(source["institutionsCsv"], source["exposuresCsv"], source["scenario"])
        scenario = dict(imported["scenario"])
        scenario.update({
            "reverse_target_defaults": 0,
            "reverse_target_equity_loss_pct": 0.98,
            "reverse_max_severity": 1.15,
        })
        reverse = reverse_stress(imported["institutions"], imported["exposures"], scenario)
        self.assertTrue(reverse["found"])
        self.assertLess(reverse["threshold_severity"], 1.15)
        self.assertTrue(reverse["non_monotonic"])
        self.assertTrue(reverse["sampled_breach_intervals"])

    def test_round_limit_reports_unprocessed_default_sources(self) -> None:
        source = fixture("regional_bank_web")
        imported = parse_bundle(source["institutionsCsv"], source["exposuresCsv"], source["scenario"])
        scenario = dict(imported["scenario"])
        scenario["max_rounds"] = 1
        result = simulate(imported["institutions"], imported["exposures"], scenario)
        self.assertTrue(result["system"]["cascade_truncated"])
        self.assertFalse(result["system"]["cascade_converged"])
        self.assertTrue(result["system"]["unprocessed_defaults"])

    def test_scenario_overrides_are_revalidated(self) -> None:
        source = fixture("resilient_diversified_core")
        imported = parse_bundle(source["institutionsCsv"], source["exposuresCsv"], source["scenario"])
        with self.assertRaisesRegex(ValueError, "between"):
            run_analysis(imported, {"deposit_runoff_rate": 1.5})
        with self.assertRaisesRegex(ValueError, "unknown"):
            run_analysis(imported, {"hidden_override": 1})


if __name__ == "__main__":
    unittest.main()
