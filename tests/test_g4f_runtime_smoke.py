import unittest

from src.bridge.discovery.registry import DiscoveryReport, inspect_python_runtime


class InstalledG4FRuntimeSmokeTests(unittest.TestCase):
    def test_installed_g4f_exposes_provider_and_model_registries(self):
        report = DiscoveryReport()
        inspect_python_runtime(report)

        self.assertTrue(report.providers, "G4F ProviderLoader returned no provider inventory")
        self.assertTrue(report.models, "G4F model registry returned no model inventory")
        self.assertTrue(
            any(model.get("providers") for model in report.models),
            "G4F model registry returned no model-to-provider mappings",
        )


if __name__ == "__main__":
    unittest.main()
