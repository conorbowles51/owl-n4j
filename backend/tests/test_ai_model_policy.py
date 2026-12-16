import unittest

from models.llm_models import AVAILABLE_MODELS, LLMProvider, get_default_model, get_model_by_id
from services.ai_model_policy import DEFAULT_POLICY, PROVIDER_DEFAULTS, validate_policy


class AIModelPolicyTests(unittest.TestCase):
    def test_current_openai_models_are_available(self):
        self.assertIsNotNone(get_model_by_id("gpt-5.6-sol"))
        self.assertIsNotNone(get_model_by_id("gpt-5.6-terra"))
        self.assertIsNotNone(get_model_by_id("gpt-5.6-luna"))
        self.assertEqual(get_default_model(LLMProvider.OPENAI).id, "gpt-5.6-terra")

    def test_default_policy_uses_quality_model_for_document_synthesis(self):
        self.assertEqual(
            DEFAULT_POLICY["ingestion_document_summary"]["model_id"],
            "gpt-5.6-sol",
        )
        self.assertEqual(DEFAULT_POLICY["chat"]["model_id"], "gpt-5.6-terra")

    def test_current_deepseek_models_are_available(self):
        self.assertIsNotNone(get_model_by_id("deepseek-v4-flash"))
        self.assertIsNotNone(get_model_by_id("deepseek-v4-pro"))
        self.assertEqual(
            get_default_model(LLMProvider.DEEPSEEK).id,
            "deepseek-v4-flash",
        )

    def test_policy_rejects_provider_model_mismatch(self):
        configuration = {key: dict(value) for key, value in DEFAULT_POLICY.items()}
        configuration["chat"] = {
            "provider": "anthropic",
            "model_id": "gpt-5.6-terra",
        }
        with self.assertRaisesRegex(ValueError, "does not belong"):
            validate_policy(configuration)

    def test_ollama_is_not_a_selectable_generative_provider(self):
        """Only an installation with its own models file offers it (services/local_models.py); this one has none."""
        from models.llm_models import active_providers
        self.assertNotIn("ollama", {getattr(provider, "value", provider) for provider in active_providers()})
        self.assertNotIn("ollama", {model.provider.value for model in AVAILABLE_MODELS})

    def test_each_cloud_provider_has_a_complete_recommended_profile(self):
        self.assertEqual(
            set(PROVIDER_DEFAULTS),
            {"openai", "anthropic", "gemini", "deepseek"},
        )
        from unittest import mock
        from services import ai_model_capabilities as cap
        cap.clear_cache()
        self.addCleanup(cap.clear_cache)
        listed = {'deepseek-flash': {'text', 'image'}, 'deepseek-v4-pro': {'text'}}
        with mock.patch.object(cap, '_fetch_deepseek', return_value=listed), \
                mock.patch('services.ai_model_policy.DEEPSEEK_API_KEY', 'k'):
            for configuration in PROVIDER_DEFAULTS.values():
                self.assertEqual(set(configuration), set(DEFAULT_POLICY))
                validate_policy(configuration, require_configured_provider=False)

    def test_a_policy_saved_before_workspace_analysis_existed_sends_it_to_deepseek(self):
        """The live policy (revision 3, 7 Aug) has no workspace_analysis entry; theory narratives took the code
        default and went to OpenAI gpt-5.6-sol (2 calls, 8-9 Nov) against the standing DeepSeek-only decision."""
        from services.ai_model_policy import _normalized_configuration
        stored = {name: {"provider": "deepseek", "model_id": "deepseek-v4-pro"}
                  for name in ("chat", "agent", "ingestion_quality", "ingestion_extraction", "ingestion_resolution",
                               "ingestion_entity_summary", "ingestion_document_summary")}
        policy = _normalized_configuration(stored)
        self.assertEqual(policy["workspace_analysis"], {"provider": "deepseek", "model_id": "deepseek-v4-pro"})
        self.assertEqual(PROVIDER_DEFAULTS["openai"]["workspace_analysis"]["provider"], "openai")


if __name__ == "__main__":
    unittest.main()
