import unittest

from src.bridge.main import app


class BridgeApplicationTests(unittest.TestCase):
    def test_compatibility_routes_are_registered(self):
        paths = {route.path for route in app.routes}
        self.assertIn("/v1/models", paths)
        self.assertIn("/v1/chat/completions", paths)
        self.assertIn("/v1/messages", paths)
        self.assertIn("/v1/responses", paths)
        self.assertIn("/v1beta/models", paths)


if __name__ == "__main__":
    unittest.main()
