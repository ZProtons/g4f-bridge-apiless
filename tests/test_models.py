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
                "providers": ["ProviderB", "ProviderA", "ProviderB"],
                "metadata": {"model_type": "Model"},
            }],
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
                "providers": ["Broken", "Working"],
                "metadata": {"model_type": "Model"},
            }],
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
            errors=[],
        )
        self.assertEqual(models.get_all_models(), [])
        build_provider.assert_not_called()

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
