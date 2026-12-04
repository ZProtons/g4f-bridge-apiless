import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.bridge.discovery.registry import (
    _inspect_runtime_models,
    inspect_python_runtime,
    _ordered_unique,
    _deduplicate,
    _model_records,
    _js_provider_records,
    _core_catalog_models,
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

    def test_js_manifest_is_catalogued_without_claiming_native_execution(self):
        rows = _js_provider_records({
            "providers": {
                "default": {"backupUrl": "https://g4f.space/v1"},
                "pollinations": {"provider": "Pollinations", "workerUrl": "https://worker.example"},
            },
            "providerLocalStorage": {"pollinations": "Pollinations-api_key"},
        })
        self.assertEqual({row["id"] for row in rows}, {"default", "pollinations"})
        pollinations = next(row for row in rows if row["id"] == "pollinations")
        self.assertEqual(pollinations["resolution"]["resolved"], None)
        self.assertEqual(pollinations["auth"]["provider_key_slot"], "Pollinations-api_key")
        self.assertTrue(pollinations["metadata"]["catalog_only"])

    def test_core_catalog_normalizes_provider_model_mapping(self):
        rows = _core_catalog_models({
            "ProviderA": ["model-one", {"id": "model-two", "vision": True}],
            "ProviderB": ["model-one"],
        })
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["provider"], "ProviderA")
        self.assertEqual(rows[0]["id"], "model-one")
        self.assertTrue(rows[1]["metadata"]["catalog_only"])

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

    def test_provider_order_is_preserved(self):
        self.assertEqual(_ordered_unique(["Second", "First", "Second"]), ["Second", "First"])

    def test_runtime_uses_g4f_generated_provider_mapping(self):
        model = SimpleNamespace(
            name="sample-model",
            base_provider="Example",
            best_provider=SimpleNamespace(providers=["Fallback"]),
            long_name=None,
        )
        class IterListProvider:
            providers = ["Preferred", "Fallback"]

        registry = SimpleNamespace(all_models=lambda: {"sample-model": model})
        generated = {"sample-model": (model, IterListProvider())}
        fake_module = SimpleNamespace(ModelRegistry=registry, __models__=generated)
        report = DiscoveryReport()
        with patch("src.bridge.discovery.registry.importlib.import_module", return_value=fake_module):
            _inspect_runtime_models(report)
        self.assertEqual(report.models[0]["providers"], ["Preferred", "Fallback"])
        self.assertEqual(report.models[0]["metadata"]["provider_mapping_source"], "g4f.models.__models__")
        self.assertEqual(report.models[0]["metadata"]["provider_declaration_type"], "IterListProvider")
        self.assertNotIn("provider_declaration", report.models[0]["metadata"])
        self.assertEqual(report.models[0]["provider_mapping_status"], "declared")

    def test_runtime_distinguishes_primary_and_extra_provider_inventory(self):
        class Alpha:
            needs_auth = False
            working = True
            supports_stream = True

        class OpenaiTemplate:
            needs_auth = True
            working = False
            supports_stream = False

        class FakeLoader:
            names = ["Alpha"]
            extra = ["APIRoute", "OpenaiTemplate", "Together"]

            @staticmethod
            def from_name(name):
                if name == "Alpha":
                    return Alpha
                if name == "OpenaiTemplate":
                    return OpenaiTemplate
                raise ImportError(f"Provider not found: {name}")

        provider_module = SimpleNamespace(ProviderLoader=FakeLoader)
        models_module = SimpleNamespace(
            ModelRegistry=SimpleNamespace(all_models=lambda: {}),
            __models__={},
        )

        def fake_import(name):
            return provider_module if name == "g4f.Provider" else models_module

        report = DiscoveryReport()
        with patch("src.bridge.discovery.registry.importlib.import_module", side_effect=fake_import):
            inspect_python_runtime(report)

        loader_source = next(
            source for source in report.sources
            if source["url"] == "python://g4f.Provider.ProviderLoader"
        )
        self.assertEqual(loader_source["primary_count"], 1)
        self.assertEqual(loader_source["extra_count"], 3)
        self.assertEqual(loader_source["resolved_count"], 2)
        self.assertEqual(loader_source["unresolved_count"], 2)
        self.assertEqual(loader_source["resolved_by_inventory"]["names"], 1)
        self.assertEqual(loader_source["resolved_by_inventory"]["extra"], 1)

        providers = {item["id"]: item for item in report.providers}
        self.assertEqual(providers["Alpha"]["metadata"]["inventory_sources"], ["names"])
        self.assertEqual(providers["OpenaiTemplate"]["metadata"]["inventory_sources"], ["extra"])
        self.assertEqual(
            providers["Together"]["resolution"]["failure_kind"],
            "not_registered_with_loader",
        )
        together_error = next(error for error in report.errors if error["source"] == "g4f.Provider:Together")
        self.assertEqual(together_error["inventory_sources"], "extra")
        self.assertEqual(together_error["error_type"], "ImportError")

    def test_runtime_marks_missing_provider_mapping(self):
        model = SimpleNamespace(
            name="unrouted-model",
            base_provider="Example",
            best_provider=None,
            long_name=None,
        )
        registry = SimpleNamespace(all_models=lambda: {"unrouted-model": model})
        fake_module = SimpleNamespace(ModelRegistry=registry, __models__={})
        report = DiscoveryReport()
        with patch("src.bridge.discovery.registry.importlib.import_module", return_value=fake_module):
            _inspect_runtime_models(report)
        self.assertEqual(report.models[0]["providers"], [])
        self.assertEqual(report.models[0]["provider_mapping_status"], "none_declared")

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
