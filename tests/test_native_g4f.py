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

    def test_groq_relay_is_blocked_even_when_loader_resolves_it(self):
        class Groq:
            pass

        loader = SimpleNamespace(from_name=lambda name: Groq)
        module = SimpleNamespace(ProviderLoader=loader)
        with patch("src.bridge.native_g4f.importlib.import_module", return_value=module):
            with self.assertRaisesRegex(NativeProviderError, "Groq.*blocked by no-relay policy"):
                build_provider(["Groq"])

    def test_provider_declaring_needs_auth_is_rejected(self):
        class AuthProvider:
            needs_auth = True

        loader = SimpleNamespace(from_name=lambda name: AuthProvider)
        module = SimpleNamespace(ProviderLoader=loader)
        with patch("src.bridge.native_g4f.importlib.import_module", return_value=module):
            with self.assertRaisesRegex(NativeProviderError, "needs_auth=True"):
                build_provider(["AuthProvider"])

    def test_agent_orchestrator_is_not_exposed_as_a_model_provider(self):
        AgentTools = type(
            "AgentTools",
            (),
            {"__module__": "g4f.Provider.AgentTools"},
        )
        loader = SimpleNamespace(from_name=lambda name: AgentTools)
        module = SimpleNamespace(ProviderLoader=loader)
        with patch("src.bridge.native_g4f.importlib.import_module", return_value=module):
            with self.assertRaisesRegex(NativeProviderError, "tool orchestrator"):
                build_provider(["AgentTools"])

    def test_provider_in_needs_auth_package_is_rejected(self):
        AuthProvider = type("AuthProvider", (), {"__module__": "g4f.Provider.needs_auth.Example"})
        loader = SimpleNamespace(from_name=lambda name: AuthProvider)
        module = SimpleNamespace(ProviderLoader=loader)
        with patch("src.bridge.native_g4f.importlib.import_module", return_value=module):
            with self.assertRaisesRegex(NativeProviderError, "authentication-required package"):
                build_provider(["AuthProvider"])

    def test_provider_with_g4f_hosted_endpoint_is_blocked(self):
        class HostedProvider:
            url = "https://api.g4f.dev/v1"

        loader = SimpleNamespace(from_name=lambda name: HostedProvider)
        module = SimpleNamespace(ProviderLoader=loader)
        with patch("src.bridge.native_g4f.importlib.import_module", return_value=module):
            with self.assertRaisesRegex(NativeProviderError, "g4f.dev"):
                build_provider(["HostedProvider"])

    def test_relay_candidate_is_removed_but_direct_fallback_remains(self):
        class Groq:
            pass

        class DirectProvider:
            url = "https://api.example-provider.com/v1"

        classes = {"Groq": Groq, "DirectProvider": DirectProvider}
        loader = SimpleNamespace(from_name=lambda name: classes[name])

        class Retry:
            def __init__(self, providers, shuffle=True):
                self.providers = providers
                self.shuffle = shuffle

        module = SimpleNamespace(ProviderLoader=loader, RetryProvider=Retry)
        with patch("src.bridge.native_g4f.importlib.import_module", return_value=module):
            self.assertIs(build_provider(["Groq", "DirectProvider"]), DirectProvider)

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
