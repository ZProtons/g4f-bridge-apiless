import unittest
from unittest.mock import patch

from src.bridge.discovery.registry import DOCS_PAGE, DiscoveryReport, discover_remote


class DocsReferenceTests(unittest.TestCase):
    def test_remote_discovery_reads_docs_page_only(self):
        html = b"<html><head><title>G4F Providers</title></head><body><h1>Live Providers</h1><h2>Core Providers</h2></body></html>"

        class Response:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return html

        report = DiscoveryReport()
        with patch("src.bridge.discovery.registry.urllib.request.urlopen", return_value=Response()) as urlopen:
            discover_remote(report)

        urlopen.assert_called_once()
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, DOCS_PAGE)
        self.assertEqual(report.sources[0]["kind"], "documentation-reference")
        self.assertEqual(report.sources[0]["title"], "G4F Providers")
        self.assertEqual(report.sources[0]["headings"], ["Live Providers", "Core Providers"])
        self.assertFalse(any("g4f.space" in source["url"] for source in report.sources))


if __name__ == "__main__":
    unittest.main()
