import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.bridge.models import get_all_models
from src.bridge.native_g4f import NativeProviderError


class NativeModelCatalogTests(unittest.TestCase):
    def test_catalog_emits_one_entry_per_loadable_provider_pair(self):
        report = SimpleNamespace(
            models=[
                {
                    "id": "model-a",
                    "source": "installed-g4f-runtime",
                    "providers": ["Preferred", "Fallback"],
                    "metadata": {"model_type": "Model"},
                },
                {
                    "id": "image-model",
                    "source": "installed-g4f-runtime",
                    "providers": ["ImageProvider"],
                    "metadata": {"model_type": "ImageModel"},
                },
                {
                    "id": "model-without-provider",
                    "source": "installed-g4f-runtime",
                    "providers": [],
                    "metadata": {"model_type": "Model"},
                },
            ],
            providers=[
                {"id": "Preferred", "sources": ["installed-g4f-runtime"], "resolution": {"resolved": True}},
                {"id": "Fallback", "sources": ["installed-g4f-runtime"], "resolution": {"resolved": True}},
            ],
            errors=[],
        )
        with patch("src.bridge.models.discover", return_value=report) as discover, \
             patch("src.bridge.models.build_provider") as build_provider:
            models = get_all_models()

        discover.assert_called_once_with(remote=True, runtime=True)
        self.assertEqual(
            [item["label"] for item in models],
            ["Fallback:model-a", "Preferred:model-a"],
        )
        self.assertEqual(build_provider.call_count, 2)
        self.assertTrue(all(item["native"] for item in models))
        self.assertTrue(all(item["backend"] == "G4F" for item in models))
        self.assertEqual([item["providers"] for item in models], [["Fallback"], ["Preferred"]])

    def test_catalog_omits_unresolvable_provider_without_hiding_working_pair(self):
        report = SimpleNamespace(
            models=[{
                "id": "sample-model",
                "source": "installed-g4f-runtime",
                "providers": ["UnavailableProvider", "AvailableProvider"],
                "metadata": {"model_type": "Model"},
            }],
            providers=[
                {"id": "UnavailableProvider", "sources": ["installed-g4f-runtime"], "resolution": {"resolved": True}},
                {"id": "AvailableProvider", "sources": ["installed-g4f-runtime"], "resolution": {"resolved": True}},
            ],
            errors=[],
        )

        def resolve(providers):
            if providers == ["UnavailableProvider"]:
                raise NativeProviderError("Provider not found: UnavailableProvider")
            return object()

        with patch("src.bridge.models.discover", return_value=report), \
             patch("src.bridge.models.build_provider", side_effect=resolve):
            models = get_all_models()

        self.assertEqual([model["label"] for model in models], ["AvailableProvider:sample-model"])


if __name__ == "__main__":
    unittest.main()
