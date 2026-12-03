import unittest

from src.bridge.discovery.registry import (
    _deduplicate,
    _model_records,
    _provider_names,
    _provider_record,
    _records,
    DiscoveryReport,
)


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
        self.assertIsNone(row["resolution"]["resolved"])

    def test_model_normalization(self):
        rows = _model_records({"models": [{"id": "m1", "provider": "Alpha"}]}, "fixture")
        self.assertEqual(rows[0]["id"], "m1")
        self.assertEqual(rows[0]["provider"], "Alpha")

    def test_provider_names_flatten_strings_and_wrappers(self):
        class ProviderGroup:
            providers = ["Alpha", "Beta"]

        self.assertEqual(_provider_names("Alpha"), ["Alpha"])
        self.assertEqual(_provider_names(ProviderGroup()), ["Alpha", "Beta"])

    def test_provider_names_accept_classes(self):
        class Alpha:
            pass

        self.assertEqual(_provider_names(Alpha), ["Alpha"])

    def test_deduplicate_merges_provenance_and_resolution(self):
        report = DiscoveryReport(providers=[
            {
                "id": "Alpha", "name": "Alpha", "source": "remote",
                "sources": ["remote"], "models": ["m1"],
                "resolution": {"resolved": None, "instantiable": None},
            },
            {
                "id": "alpha", "name": "Alpha", "source": "installed-g4f-runtime",
                "sources": ["installed-g4f-runtime"], "models": ["m2"],
                "resolution": {"resolved": True, "instantiable": None},
                "auth": {"needs_auth": False},
                "metadata": {"class": "Alpha"},
            },
        ])
        _deduplicate(report)
        self.assertEqual(len(report.providers), 1)
        self.assertEqual(set(report.providers[0]["models"]), {"m1", "m2"})
        self.assertEqual(set(report.providers[0]["sources"]), {"remote", "installed-g4f-runtime"})
        self.assertTrue(report.providers[0]["resolution"]["resolved"])

    def test_model_provider_links_are_attached(self):
        report = DiscoveryReport(
            providers=[{
                "id": "Alpha", "name": "Alpha", "source": "runtime",
                "models": [], "resolution": {"resolved": True},
            }],
            models=[{
                "id": "m1", "name": "m1", "provider": "OpenAI",
                "providers": ["Alpha"], "source": "runtime",
            }],
        )
        _deduplicate(report)
        self.assertEqual(report.providers[0]["models"], ["m1"])


if __name__ == "__main__":
    unittest.main()
