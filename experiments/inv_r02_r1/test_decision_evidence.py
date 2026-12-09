"""Pruebas unitarias de las correcciones metodológicas de INV-R02-R1 ($0.00 USD)."""

import unittest

from decision_evidence import (
    DecisionConfig,
    Hypothesis,
    OracleContract,
    Probe,
    expected_information_gain,
    run_policy_r1,
    update_posterior,
)


class TestDecisionEvidenceR1(unittest.TestCase):
    def test_partial_scope_never_allows_compile_without_e2e(self) -> None:
        o_part = OracleContract("schema", "partial_schema", 0.0, 5.0, 1.0, False)
        hyps = [
            Hypothesis("h1", "h1", lambda x: "A"),
            Hypothesis("h2", "h2", lambda x: "B"),
        ]
        probes = [
            Probe(f"p{i}", f"sig_{i}", o_part, {"h1": "A", "h2": "B"}, "A", ("A", "B"))
            for i in range(5)
        ]
        cfg = DecisionConfig(min_e2e_observations_for_compile=1)
        for pol in ("P0", "P1", "P1+", "P2", "P3", "P4"):
            res = run_policy_r1(pol, hyps, probes, cfg, seed=1)
            self.assertEqual(res.decision, "abstain", f"{pol} compiló solo con pruebas parciales!")

    def test_correlated_duplicate_signature_does_not_inflate_posterior(self) -> None:
        o_e2e = OracleContract("e2e", "end_to_end", 0.002, 500.0, 0.90, True)
        p1 = Probe("p1", "same_sig", o_e2e, {"h1": "A", "h2": "B"}, "A", ("A", "B"))
        p2 = Probe("p2", "same_sig", o_e2e, {"h1": "A", "h2": "B"}, "A", ("A", "B"))
        prior = {"h1": 0.425, "h2": 0.425, "__NULL__": 0.15}
        seen: set[str] = set()
        post1 = update_posterior(prior, p1, "A", seen)
        seen.add(p1.evidence_signature)
        post2 = update_posterior(post1, p2, "A", seen)
        self.assertEqual(post1, post2)
        self.assertEqual(expected_information_gain(post1, p2, seen), 0.0)

    def test_p4_stops_when_voi_below_cost(self) -> None:
        o_exp = OracleContract("very_exp", "end_to_end", 5.00, 10000.0, 0.95, True)
        hyps = [
            Hypothesis("h1", "h1", lambda x: "A"),
            Hypothesis("h2", "h2", lambda x: "B"),
        ]
        probes = [Probe("p_exp", "s1", o_exp, {"h1": "A", "h2": "B"}, "A", ("A", "B"))]
        # Horizonte N=10, fallback=0.05 -> riesgo máximo abstenerse = $0.50 < coste prueba $5.00
        cfg = DecisionConfig(horizon_n=10, fallback_cost_usd=0.05, budget_usd_cap=10.0)
        res = run_policy_r1("P4", hyps, probes, cfg, seed=0)
        self.assertEqual(res.queries_used, 0)
        self.assertEqual(res.decision, "abstain")

    def test_p1_plus_skips_redundant_cheap_probes(self) -> None:
        o_cheap = OracleContract("cheap", "partial_local", 0.0, 5.0, 1.0, False)
        o_e2e = OracleContract("e2e", "end_to_end", 0.002, 500.0, 0.95, True)
        hyps = [
            Hypothesis("h1", "h1", lambda x: "A"),
            Hypothesis("h2", "h2", lambda x: "B"),
        ]
        # 5 pruebas baratas 100% redundantes (ambas predicen "A") + 1 E2E discriminante
        probes = [
            Probe(f"red_{i}", f"red_{i}", o_cheap, {"h1": "A", "h2": "A"}, "A", ("A", "B"))
            for i in range(5)
        ] + [
            Probe("disc", "disc", o_e2e, {"h1": "A", "h2": "B"}, "A", ("A", "B")),
        ]
        cfg = DecisionConfig(prior_null=0.05, horizon_n=100, error_loss_usd=0.20)
        r_p1 = run_policy_r1("P1", hyps, probes, cfg, seed=3)
        r_p1p = run_policy_r1("P1+", hyps, probes, cfg, seed=3)
        self.assertLess(r_p1p.queries_used, r_p1.queries_used)


if __name__ == "__main__":
    unittest.main()
