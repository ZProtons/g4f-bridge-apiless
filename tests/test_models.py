import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.bridge import models


class NativeModelCatalogueTests(unittest.TestCase):
    @patch("src.bridge.models.build_provider")
    @patch("src.bridge.models.discover")
    def test_catalogue_emits_one_entry_per_declared_provider(self, discover, build_provider):
        discover.return_value = SimpleNamespace(
            models=[{
                "id": "sample-model",
                "source": "installed-g4f-runtime",
                "providers": ["ProviderB", "ProviderA", "ProviderB"],
                "metadata": {"model_type": "Model"},
            }],
            providers=[
                {"id": "ProviderA", "sources": ["installed-g4f-runtime"], "resolution": {"resolved": True}},
                {"id": "ProviderB", "sources": ["installed-g4f-runtime"], "resolution": {"resolved": True}},
            ],
            errors=[],
        )
        result = models.get_all_models()
        self.assertEqual(
            [item["label"] for item in result],
            ["ProviderA:sample-model", "ProviderB:sample-model"],
        )
        self.assertEqual([item["providers"] for item in result], [["ProviderA"], ["ProviderB"]])
        self.assertTrue(all(item["native"] for item in result))
        self.assertEqual(build_provider.call_count, 2)
        discover.assert_called_once_with(remote=True, runtime=True)

    @patch("src.bridge.models.build_provider")
    @patch("src.bridge.models.discover")
    def test_unresolvable_provider_is_omitted_without_hiding_alternative(self, discover, build_provider):
        discover.return_value = SimpleNamespace(
            models=[{
                "id": "sample-model",
                "source": "installed-g4f-runtime",
                "providers": ["Broken", "Working"],
                "metadata": {"model_type": "Model"},
            }],
            providers=[
                {"id": "Broken", "sources": ["installed-g4f-runtime"], "resolution": {"resolved": True}},
                {"id": "Working", "sources": ["installed-g4f-runtime"], "resolution": {"resolved": True}},
            ],
            errors=[],
        )

        def resolve(names):
            if names == ["Broken"]:
                raise models.NativeProviderError("not loadable")
            return object()

        build_provider.side_effect = resolve
        result = models.get_all_models()
        self.assertEqual([item["label"] for item in result], ["Working:sample-model"])

    @patch("src.bridge.models.build_provider")
    @patch("src.bridge.models.discover")
    def test_non_chat_model_types_are_not_exposed(self, discover, build_provider):
        discover.return_value = SimpleNamespace(
            models=[{
                "id": "image-model",
                "providers": ["ProviderA"],
                "metadata": {"model_type": "ImageModel"},
            }],
            providers=[],
            errors=[],
        )
        self.assertEqual(models.get_all_models(), [])
        build_provider.assert_not_called()

    @patch("src.bridge.models.build_provider")
    @patch("src.bridge.models.discover")
    def test_non_chat_provider_families_are_not_exposed_to_chat_clients(self, discover, build_provider):
        discover.return_value = SimpleNamespace(
            models=[
                {"id": "text-model", "source": "g4f-core-catalog", "providers": ["Pollinations"],
                 "metadata": {}},
                {"id": "voice-model", "source": "g4f-core-catalog", "providers": ["PollinationsAudio"],
                 "metadata": {}},
                {"id": "image-model", "source": "g4f-core-catalog", "providers": ["PollinationsImage"],
                 "metadata": {}},
                {"id": "search", "source": "g4f-core-catalog", "providers": ["BraveSearch"],
                 "metadata": {}},
            ],
            providers=[
                {"id": name, "sources": ["installed-g4f-runtime"], "resolution": {"resolved": True}}
                for name in ("Pollinations", "PollinationsAudio", "PollinationsImage", "BraveSearch")
            ],
            errors=[],
        )
        result = models.get_all_models()
        self.assertEqual([item["label"] for item in result], ["Pollinations:text-model"])
        build_provider.assert_called_once_with(["Pollinations"])

    @patch("src.bridge.models.build_provider")
    @patch("src.bridge.models.discover")
    def test_remote_model_ids_are_admitted_only_for_native_runtime_providers(self, discover, build_provider):
        discover.return_value = SimpleNamespace(
            models=[{
                "id": "deepseek-v4",
                "provider": "Pollinations",
                "providers": ["Pollinations"],
                "source": "g4f-core-catalog",
                "metadata": {"catalog_only": True},
            }],
            providers=[{
                "id": "Pollinations",
                "sources": ["installed-g4f-runtime", "g4f-core-catalog"],
                "resolution": {"resolved": True},
            }],
            errors=[],
        )
        result = models.get_all_models()
        self.assertEqual([item["label"] for item in result], ["Pollinations:deepseek-v4"])
        self.assertEqual(result[0]["source"], "g4f-core-catalog")

    @patch("src.bridge.models.build_provider")
    @patch("src.bridge.models.discover")
    def test_provider_resolution_is_cached_across_model_ids(self, discover, build_provider):
        discover.return_value = SimpleNamespace(
            models=[
                {"id": "model-one", "source": "installed-g4f-runtime", "providers": ["ProviderA"], "metadata": {"model_type": "Model"}},
                {"id": "model-two", "source": "installed-g4f-runtime", "providers": ["ProviderA"], "metadata": {"model_type": "Model"}},
            ],
            providers=[{"id": "ProviderA", "sources": ["installed-g4f-runtime"], "resolution": {"resolved": True}}],
            errors=[],
        )
        result = models.get_all_models()
        self.assertEqual(len(result), 2)
        build_provider.assert_called_once_with(["ProviderA"])

    def test_best_selection_round_robins_across_providers(self):
        pairs = [
            {"provider": "A", "id": "a1"},
            {"provider": "A", "id": "a2"},
            {"provider": "A", "id": "a3"},
            {"provider": "B", "id": "b1"},
            {"provider": "C", "id": "c1"},
        ]
        selected = models.select_diverse_models(pairs, 3)
        self.assertEqual([item["provider"] for item in selected], ["A", "B", "C"])

    @patch("src.bridge.models.build_provider")
    @patch("src.bridge.models.discover")
    def test_catalog_distinguishes_native_candidates_from_remote_only(self, discover, build_provider):
        discover.return_value = SimpleNamespace(
            models=[
                {"id": "native-model", "providers": ["Native"], "source": "installed-g4f-runtime"},
                {"id": "remote-model", "providers": ["BrowserOnly"], "source": "g4f-js-provider-catalog"},
            ],
            providers=[
                {"id": "Native", "sources": ["installed-g4f-runtime"], "resolution": {"resolved": True}},
                {"id": "BrowserOnly", "sources": ["g4f-js-provider-catalog"], "resolution": {"resolved": None}},
            ],
            errors=[],
        )
        result = models.get_catalog_models()
        self.assertEqual(len(result), 2)
        native = next(item for item in result if item["id"] == "native-model")
        remote = next(item for item in result if item["id"] == "remote-model")
        self.assertEqual(native["execution_status"], "native-candidate")
        self.assertEqual(remote["execution_status"], "catalog-only")

    @patch("src.bridge.models.create_chat_completion")
    def test_live_probe_requires_nonempty_completion(self, create_completion):
        async def fake_completion(payload, model_obj):
            return {"choices": [{
                "message": {"role": "assistant", "content": "G4F_OK"}
            }]}

        create_completion.side_effect = fake_completion
        pair = {
            "id": "sample-model",
            "label": "ProviderA:sample-model",
            "providers": ["ProviderA"],
            "native": True,
        }
        self.assertTrue(models.test_model_live(pair))
        create_completion.assert_called_once()

    @patch("src.bridge.models.create_chat_completion")
    def test_live_probe_rejects_empty_completion(self, create_completion):
        async def fake_completion(payload, model_obj):
            return {"choices": [{
                "message": {"role": "assistant", "content": ""}
            }]}

        create_completion.side_effect = fake_completion
        pair = {
            "id": "sample-model",
            "label": "ProviderA:sample-model",
            "providers": ["ProviderA"],
            "native": True,
        }
        self.assertFalse(models.test_model_live(pair))


if __name__ == "__main__":
    unittest.main()
