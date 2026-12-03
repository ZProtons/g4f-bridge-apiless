import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.bridge.native_g4f import (
    NativeProviderError,
    build_provider,
    normalize_chunk,
    normalize_completion,
)


class NativeG4FTests(unittest.TestCase):
    def test_missing_mapping_fails_closed(self):
        with self.assertRaises(NativeProviderError):
            build_provider([])

    def test_provider_resolution_uses_declared_class(self):
        class NativeAlpha:
            pass

        loader = SimpleNamespace(from_name=lambda name: NativeAlpha)
        module = SimpleNamespace(ProviderLoader=loader)
        with patch("src.bridge.native_g4f.importlib.import_module", return_value=module):
            self.assertIs(build_provider(["NativeAlpha"]), NativeAlpha)

    def test_multiple_candidates_preserve_order(self):
        class First:
            pass

        class Second:
            pass

        class Retry:
            def __init__(self, providers, shuffle=True):
                self.providers = providers
                self.shuffle = shuffle

        loader = SimpleNamespace(from_name=lambda name: {"First": First, "Second": Second}[name])
        module = SimpleNamespace(ProviderLoader=loader, RetryProvider=Retry)
        with patch("src.bridge.native_g4f.importlib.import_module", return_value=module):
            result = build_provider(["First", "Second"])
        self.assertEqual(result.providers, [First, Second])
        self.assertFalse(result.shuffle)

    def test_completion_string_becomes_openai_response(self):
        result = normalize_completion("hello", "sample-model")
        self.assertEqual(result["model"], "sample-model")
        self.assertEqual(result["choices"][0]["message"]["content"], "hello")

    def test_chunk_string_becomes_openai_delta(self):
        result = normalize_chunk("hello", "sample-model", "chatcmpl-test", 123)
        self.assertEqual(result["choices"][0]["delta"]["content"], "hello")
        self.assertEqual(result["object"], "chat.completion.chunk")


if __name__ == "__main__":
    unittest.main()
