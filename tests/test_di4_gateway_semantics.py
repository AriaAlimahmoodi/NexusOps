import json
import unittest
from types import SimpleNamespace

from tools.ollama_semantic_assist import OllamaSemanticAssistant


class FixtureGateway:
    def __init__(self, *, model="qwen/qwen3.8-27b", fallback_model="qwen3:8b"):
        self.settings = SimpleNamespace(provider="groq", model=model)
        self.fallback = SimpleNamespace(settings=SimpleNamespace(provider="ollama", model=fallback_model))
        self.calls = []
        self.last_attempts = ()

    def generate_structured(self, messages, response_format):
        self.calls.append((messages, response_format))
        self.last_attempts = ({"model": "qwen3:8b", "outcome": "model_response"},)
        return json.dumps({
            "suggestions": [
                {"source_field": "title", "candidate_dataset_id": "catalog", "candidate_field": "name",
                 "relation": "synonym", "confidence": 0.9, "rationale": "Header meaning."},
                {"source_field": "title", "candidate_dataset_id": "injected", "candidate_field": "name",
                 "relation": "synonym", "confidence": 1, "rationale": "Unknown target."},
            ],
            "bilingual_pair_suggestions": [],
        })


class GatewaySemanticsTests(unittest.TestCase):
    profiles = [{"dataset_id": "catalog", "fields": {"name": {"type": "keyword"}}}]
    source = {"columns": {"title": {"inferred_type": "string", "sample_values": ["private-record"]}}}

    def test_shared_gateway_only_and_review_required(self):
        gateway = FixtureGateway()
        result = OllamaSemanticAssistant(gateway=gateway).analyze(self.source, self.profiles)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["model"], "qwen3:8b")
        self.assertEqual(len(result["suggestions"]), 1)
        self.assertEqual(result["rejected_model_items"], 1)
        self.assertFalse(result["suggestions"][0]["automatically_accepted"])
        messages, response_format = gateway.calls[0]
        self.assertNotIn("private-record", str(messages))
        self.assertEqual(response_format["type"], "json_schema")

    def test_unapproved_primary_or_fallback_never_called(self):
        for gateway in (FixtureGateway(model="openai/gpt-oss-120b"),
                        FixtureGateway(fallback_model="qwen3:4b")):
            result = OllamaSemanticAssistant(gateway=gateway).analyze(self.source, self.profiles)
            self.assertEqual(result["status"], "unavailable")
            self.assertFalse(gateway.calls)

    def test_unavailable_returns_no_suggestions(self):
        gateway = FixtureGateway()
        def unavailable(*args):
            raise RuntimeError("fixture unavailable")
        gateway.generate_structured = unavailable
        result = OllamaSemanticAssistant(gateway=gateway).analyze(self.source, self.profiles)
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["suggestions"], [])


if __name__ == "__main__":
    unittest.main()
