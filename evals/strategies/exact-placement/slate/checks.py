"""Regression checks on generated fixtures; validate aggregate counts if supplied."""

import json
import sys
import unittest
from pathlib import Path
import numpy as np

from study import design, family, held_site, site


class ConditionalBoard(unittest.TestCase):
    def setUp(self):
        self.q = family("Acme fun facts")
        self.t = "https://acme.example/about"
        self.urls = [
            "https://other.gov/topics",
            "https://other.gov/more",
            "https://host.edu/a",
        ]
        self.auth = {"other.gov": (12, 8.0), "acme.example": (500, 490.0)}

    def test_all_slots_and_no_rank_input(self):
        matrices = []
        for k in range(4):
            slate = self.urls[:k] + [self.t] + self.urls[k:]
            matrices.append(design(self.q, slate, k, self.auth))
        for ordered, neutral, brand in matrices:
            np.testing.assert_array_equal(ordered, matrices[0][0])
            np.testing.assert_array_equal(neutral, matrices[0][1])
            self.assertTrue(brand)
            self.assertEqual(ordered.shape[0], 4)

    def test_ignores_candidate_authority(self):
        slate = [self.t] + self.urls
        x = design(self.q, slate, 0, self.auth)
        y = design(self.q, slate, 0, {"other.gov": self.auth["other.gov"]})
        np.testing.assert_array_equal(x[0], y[0])

    def test_order_ablation_and_domain_break(self):
        a = design(self.q, [self.t] + self.urls, 0, self.auth)
        b = design(self.q, [self.t] + list(reversed(self.urls)), 0, self.auth)
        np.testing.assert_allclose(a[1], b[1], atol=1e-14)
        self.assertFalse(np.allclose(a[0], b[0]))
        self.assertEqual(a[0][:, -1].tolist(), [0, 1, 0, 0])

    def test_registered_site_is_hash_unit(self):
        self.assertEqual(site("https://shop.x.co.uk/a"), "x.co.uk")
        self.assertEqual(
            held_site(site("https://shop.x.co.uk/a")),
            held_site(site("https://x.co.uk/b")),
        )
        self.assertNotEqual(
            site("https://alpha.github.io"), site("https://beta.github.io")
        )

    def test_report_identities(self):
        r = json.loads(Path(__file__).with_name("results.json").read_text())["10"]
        v = r["metrics"]["slate"]
        self.assertEqual(r["held_examples"], sum(r["rank_counts_test"]))
        exact_named = round(v["named_next_calls"] * v["named_next_precision"])
        exact_append = round(v["append_calls"] * v["append_precision"])
        self.assertEqual(round(v["exact"] * v["n"]), exact_named + exact_append)
        self.assertEqual(v["n"], v["append_calls"] + v["named_next_calls"])


if __name__ == "__main__":
    unittest.main()
