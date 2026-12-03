import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.bridge.models import get_all_models
from src.bridge.native_g4f import NativeProviderError


class NativeModelCatalogTests(unittest.TestCase):
    def test_catalog_keeps_models_with_loadable_provider_classes(self):
        report = SimpleNamespace(
            models=[
                {"id": "model-a", "providers": ["Preferred", "Fallback"]},
                {"id": "model-b", "providers": []},
            ],
            errors=[],
        )
        with patch("src.bridge.discovery.discover", return_value=report) as discover, \
             patch("src.bridge.models.build_provider") as build_provider:
            models = get_all_models()

        discover.assert_called_once_with(remote=False, runtime=True)
        build_provider.assert_called_once_with(["Preferred", "Fallback"])
        self.assertEqual(len(models), 1)
        self.assertEqual(models[0]["id"], "model-a")
        self.assertEqual(models[0]["providers"], ["Preferred", "Fallback"])
        self.assertTrue(models[0]["native"])
        self.assertEqual(models[0]["backend"], "G4F")

    def test_catalog_omits_models_when_no_provider_can_be_loaded(self):
        report = SimpleNamespace(
            models=[
                {"id": "deepseek-v3", "providers": ["Together"]},
                {"id": "working-model", "providers": ["AvailableProvider"]},
            ],
            errors=[],
        )

        def resolve(providers):
            if providers == ["Together"]:
                raise NativeProviderError("Provider not found: Together")

        with patch("src.bridge.discovery.discover", return_value=report), \
             patch("src.bridge.models.build_provider", side_effect=resolve):
            models = get_all_models()

        self.assertEqual([model["id"] for model in models], ["working-model"])


if __name__ == "__main__":
    unittest.main()
