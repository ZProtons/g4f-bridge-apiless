import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.bridge.models import get_all_models


class NativeModelCatalogTests(unittest.TestCase):
    def test_catalog_comes_from_local_g4f_runtime_and_keeps_provider_order(self):
        report = SimpleNamespace(
            models=[
                {"id": "model-a", "providers": ["Preferred", "Fallback"]},
                {"id": "model-b", "providers": []},
            ],
            errors=[],
        )
        with patch("src.bridge.discovery.discover", return_value=report) as discover:
            models = get_all_models()

        discover.assert_called_once_with(remote=False, runtime=True)
        self.assertEqual(len(models), 1)
        self.assertEqual(models[0]["id"], "model-a")
        self.assertEqual(models[0]["providers"], ["Preferred", "Fallback"])
        self.assertTrue(models[0]["native"])
        self.assertEqual(models[0]["backend"], "G4F")


if __name__ == "__main__":
    unittest.main()
