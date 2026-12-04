import unittest
from unittest.mock import patch

from src.bridge.discovery.registry import DOCS_PAGE, DiscoveryReport, discover_remote


class DocsReferenceTests(unittest.TestCase):
    def test_remote_discovery_reads_docs_and_public_catalogue_metadata(self):
        html = b"<html><head><title>G4F Providers</title></head><body><h1>Live Providers</h1><h2>Core Providers</h2></body></html>"

        class Response:
            status = 200
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self):
                return html

        def fake_json(url, timeout):
            if url.endswith("/providers.json"):
                return {"providers": {"pollinations": {"provider": "Pollinations"}}}
            if url.endswith("/providers"):
                return [{"id": "Pollinations", "name": "Pollinations"}]
            if url.endswith("/models"):
                return {"Pollinations": ["model-one", "model-two"]}
            raise AssertionError(url)

        report = DiscoveryReport()
        with patch("src.bridge.discovery.registry.urllib.request.urlopen", return_value=Response()) as urlopen:
            with patch("src.bridge.discovery.registry._get_json", side_effect=fake_json) as get_json:
                discover_remote(report)

        urlopen.assert_called_once()
        self.assertEqual(urlopen.call_args.args[0].full_url, DOCS_PAGE)
        self.assertEqual(get_json.call_count, 3)
        docs = next(source for source in report.sources if source.get("kind") == "documentation-reference")
        self.assertEqual(docs["title"], "G4F Providers")
        self.assertEqual(docs["headings"], ["Live Providers", "Core Providers"])
        self.assertEqual({model["id"] for model in report.models}, {"model-one", "model-two"})
        self.assertTrue(all(model["metadata"]["catalog_only"] for model in report.models))
        self.assertTrue(any("g4f.space/backend-api/v2/models" in source["url"] for source in report.sources))


if __name__ == "__main__":
    unittest.main()
