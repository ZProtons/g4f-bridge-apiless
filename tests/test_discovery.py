import unittest

from src.bridge.discovery.registry import _model_records, _provider_record, _records, DiscoveryReport, _deduplicate


class DiscoveryNormalizationTests(unittest.TestCase):
    def test_list_envelope(self):
        self.assertEqual(_records({"data": [{"id": "Alpha"}]}), [{"id": "Alpha"}])

    def test_mapping_registry(self):
        rows = _records({"Alpha": {"baseUrl": "https://example.test"}, "Beta": {"models": ["m1"]}})
        self.assertEqual({row["name"] for row in rows}, {"Alpha", "Beta"})

    def test_provider_normalization(self):
        row = _provider_record(
            {"id": "Alpha", "baseUrl": "https://example.test", "models": ["m1"], "requiresAuth": True},
            "fixture",
        )
        self.assertEqual(row["id"], "Alpha")
        self.assertEqual(row["base_url"], "https://example.test")
        self.assertEqual(row["models"], ["m1"])
        self.assertTrue(row["auth"])

    def test_model_normalization(self):
        rows = _model_records({"models": [{"id": "m1", "provider": "Alpha"}]}, "fixture")
        self.assertEqual(rows[0]["id"], "m1")
        self.assertEqual(rows[0]["provider"], "Alpha")

    def test_deduplicate_merges_provenance(self):
        report = DiscoveryReport(providers=[
            {"id": "Alpha", "name": "Alpha", "source": "remote", "models": ["m1"], "metadata": {}},
            {"id": "alpha", "name": "Alpha", "source": "installed-g4f-runtime", "models": ["m2"], "metadata": {"class": "Alpha"}},
        ])
        _deduplicate(report)
        self.assertEqual(len(report.providers), 1)
        self.assertEqual(set(report.providers[0]["models"]), {"m1", "m2"})
        self.assertIn("installed-g4f-runtime", report.providers[0]["sources"])


if __name__ == "__main__":
    unittest.main()
