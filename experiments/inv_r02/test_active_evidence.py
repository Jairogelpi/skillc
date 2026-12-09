"""Pruebas unitarias de invariantes matemáticos y contractuales para INV-R02 ($0.00 USD)."""

import unittest

from active_evidence import (
    AcquisitionConfig,
    Hypothesis,
    OracleContract,
    Probe,
    expected_information_gain,
    posterior_after,
    run_policy,
)


class TestActiveEvidenceInvariants(unittest.TestCase):
    def test_zero_api_cost_never_divides_by_zero(self) -> None:
        o_zero = OracleContract("zero", "schema_probe", 0.0, 0.0, 1.0, "schema")
        self.assertGreater(o_zero.effective_cost(), 0.0)
        o_comp = OracleContract("comp", "local_test", 0.0, 200.0, 1.0, "local")
        self.assertGreater(o_comp.effective_cost(), o_zero.effective_cost())

    def test_redundant_probe_has_zero_eig(self) -> None:
        o = OracleContract("o1", "local_test", 0.0, 10.0, 1.0, "local")
        prior = {"h1": 0.45, "h2": 0.45, "__NULL__": 0.10}
        # Si todas las hipótesis predicen "A", la prueba es redundante (aunque __NULL__ sea uniforme,
        # para 2 hipótesis idénticas la única información sería sobre __NULL__, y si prior_null==0 es exactamente 0).
        prior_no_null = {"h1": 0.5, "h2": 0.5, "__NULL__": 0.0}
        p_red = Probe("p_red", o, None, {"h1": "A", "h2": "A"}, "A", ("A", "B"))
        self.assertAlmostEqual(expected_information_gain(prior_no_null, p_red), 0.0, places=9)
        p_disc = Probe("p_disc", o, None, {"h1": "A", "h2": "B"}, "A", ("A", "B"))
        self.assertGreater(expected_information_gain(prior, p_disc), expected_information_gain(prior, p_red))

    def test_missing_true_hypothesis_triggers_abstention(self) -> None:
        o = OracleContract("o_exact", "local_test", 0.001, 10.0, 1.0, "exact")
        hyps = [
            Hypothesis("h1", "always A", lambda x: "A"),
            Hypothesis("h2", "always B", lambda x: "B"),
        ]
        # El mundo real devuelve "C" en todas las pruebas -> ni h1 ni h2 son correctas!
        probes = [
            Probe(f"p{i}", o, i, {"h1": "A", "h2": "B"}, "C", ("A", "B", "C"))
            for i in range(4)
        ]
        cfg = AcquisitionConfig(prior_null=0.15, accept_threshold=0.88, abstain_null_threshold=0.45)
        for pol in ("P0", "P1", "P2", "P3"):
            res = run_policy(pol, hyps, probes, cfg, seed=7)
            self.assertEqual(res.decision, "abstain", f"{pol} debió abstenerse cuando h* ∉ H")
            self.assertIsNone(res.selected_hyp_id)
            self.assertGreaterEqual(res.posterior["__NULL__"], 0.45)

    def test_imperfect_oracle_does_not_permanently_eliminate_true_hypothesis(self) -> None:
        o_noisy = OracleContract("b1_noisy", "full_agent_b1", 0.05, 5000.0, 0.85, "e2e")
        prior = {"h_true": 0.45, "h_false": 0.45, "__NULL__": 0.10}
        p = Probe("p1", o_noisy, None, {"h_true": "A", "h_false": "B"}, "A", ("A", "B"))
        # Simular que el oráculo imperfecto se equivoca y devuelve "B"
        post = posterior_after(prior, p, "B")
        self.assertGreater(post["h_true"], 0.0, "Un oráculo imperfecto nunca debe asignar probabilidad 0")
        self.assertLess(post["h_true"], prior["h_true"])

    def test_p3_prefers_cheap_discriminating_probe_over_expensive_redundant_or_equal_probe(self) -> None:
        o_cheap = OracleContract("schema", "schema_probe", 0.0, 5.0, 1.0, "schema")
        o_exp = OracleContract("b1", "full_agent_b1", 0.05, 5000.0, 0.90, "e2e")
        hyps = [
            Hypothesis("h1", "h1", lambda x: "A"),
            Hypothesis("h2", "h2", lambda x: "B"),
        ]
        probes = [
            Probe("p_exp", o_exp, None, {"h1": "A", "h2": "B"}, "A", ("A", "B")),
            Probe("p_cheap", o_cheap, None, {"h1": "A", "h2": "B"}, "A", ("A", "B")),
        ]
        cfg = AcquisitionConfig(prior_null=0.10, accept_threshold=0.80, max_null_for_accept=0.20)
        res_p3 = run_policy("P3", hyps, probes, cfg, seed=1)
        self.assertEqual(res_p3.steps[0].probe_id, "p_cheap")
        self.assertEqual(res_p3.total_api_cost_usd, 0.0)
        self.assertEqual(res_p3.selected_hyp_id, "h1")


if __name__ == "__main__":
    unittest.main()
