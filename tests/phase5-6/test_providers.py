import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ai-gateway/overlay/usr/lib/nanite-gateway"))
from providers import ProviderError, SPECS, completion_options, discover_models, validate_provider


class ProviderTests(unittest.TestCase):
    def test_models_and_provider_specific_auth(self):
        for kind, expected_model in {
            "openai": "openai/gpt-example",
            "anthropic": "anthropic/claude-example",
            "gemini": "gemini/gemini-example",
            "openrouter": "openrouter/vendor/open-example",
            "huggingface": "openai/vendor/hf-example:fastest",
            "mistral": "mistral/mistral-example",
            "groq": "groq/groq-example",
            "deepseek": "deepseek/deepseek-example",
        }.items():
            with self.subTest(kind=kind):
                options = completion_options({"kind": kind}, expected_model.partition("/")[2], {"api_key": "dummy"})
                self.assertEqual(options["model"], expected_model)
                self.assertEqual(options["api_key"], "dummy")
                if kind == "gemini":
                    self.assertNotIn("api_base", options)
                else:
                    self.assertTrue(options["api_base"].startswith("https://"))
                with self.assertRaisesRegex(ProviderError, "Configure credentials"):
                    completion_options({"kind": kind}, "model", {})

        self.assertEqual(completion_options({"kind": "ollama"}, "gemma3:1b", {}), {
            "model": "ollama_chat/gemma3:1b", "api_base": "http://127.0.0.1:11434",
        })
        custom = completion_options({"kind": "custom", "endpoint": "http://[::1]:8080/v1/"}, "local", {})
        self.assertEqual(custom, {"model": "openai/local", "api_base": "http://[::1]:8080/v1", "api_key": "nanite-local"})
        bedrock = completion_options({"kind": "bedrock", "region": "us-east-1", "aws_profile": "dev"},
                                     "us.vendor.model-v1:0", {})
        self.assertEqual(bedrock, {
            "model": "bedrock/us.vendor.model-v1:0", "aws_profile_name": "dev", "aws_region_name": "us-east-1",
        })
        azure_config = {"kind": "azure", "endpoint": "https://resource.openai.azure.com/"}
        azure = completion_options(azure_config, "deployment-1", {"azure_ad_token": "test-entra-token"})
        self.assertEqual(azure, {"model": "azure/deployment-1", "api_base": "https://resource.openai.azure.com",
                                 "api_version": "2024-10-21", "azure_ad_token": "test-entra-token"})
        self.assertIsNone(discover_models(azure_config, {}, 1))
        self.assertEqual(len(SPECS), 12)

    def test_invalid_endpoint_or_credentials_do_not_echo_secrets(self):
        for endpoint in ("http://openai.example/v1", "https://:pass-secret@secure.example/v1",
                         "https://secure.example/v1?key=secret", "https://secure.example:abc",
                         "https://secure.example/\npath", "http://127.0.0.1:80"):
            with self.subTest(endpoint=endpoint), self.assertRaises(ProviderError) as exc:
                validate_provider({"kind": "openai", "endpoint": endpoint})
            self.assertNotIn("secret", str(exc.exception))
        with self.assertRaisesRegex(ProviderError, "Configure an AWS region"):
            validate_provider({"kind": "bedrock", "endpoint": "https://other.example"})
        with self.assertRaises(ProviderError):
            validate_provider({"kind": "ollama", "endpoint": "http://192.168.0.100:11434"})
        with self.assertRaises(ProviderError):
            completion_options({"kind": "openai"}, "../route", {"api_key": "dummy"})
        with self.assertRaises(ProviderError):
            completion_options({"kind": "openai"}, "model", {"api_key": "dummy\nfalse-header"})

    @patch("providers._json_response")
    def test_paginated_model_discovery(self, response):
        response.side_effect = [
            {"models": [{"name": "models/a", "supportedGenerationMethods": ["generateContent"]},
                        {"name": "models/embed", "supportedGenerationMethods": ["embedContent"]}],
             "nextPageToken": "next & more"},
            {"models": [{"name": "models/a", "supportedGenerationMethods": ["generateContent"]},
                        {"name": "models/b", "supportedGenerationMethods": ["generateContent"]}]},
        ]
        self.assertEqual(discover_models({"kind": "gemini"}, {"api_key": "dummy"}, 5), ["a", "b"])
        url, auth, timeout = response.call_args.args
        self.assertEqual(parse_qs(urlsplit(url).query), {"pageSize": ["100"], "pageToken": ["next & more"]})
        self.assertEqual(urlsplit(url).path, "/v1beta/models")
        self.assertEqual(auth, {"X-Goog-Api-Key": "dummy"})
        self.assertGreater(timeout, 0)
        self.assertLessEqual(timeout, 5)
        self.assertNotIn("dummy", url)
        response.side_effect = [{"data": [{"id": "claude-a"}], "has_more": True, "last_id": "claude-a"},
                                {"data": [{"id": "claude-b"}]}]
        self.assertEqual(discover_models({"kind": "anthropic"}, {"api_key": "dummy"}, 5),
                         ["claude-a", "claude-b"])
        url, auth, _ = response.call_args.args
        self.assertEqual(parse_qs(urlsplit(url).query), {"limit": ["100"], "after_id": ["claude-a"]})
        self.assertEqual(auth, {"X-Api-Key": "dummy", "Anthropic-Version": "2023-06-01"})

    def test_bedrock_reads_profile_chain_and_lists_text_models(self):
        boto3 = ModuleType("boto3")
        botocore = ModuleType("botocore")
        config = ModuleType("botocore.config")
        errors = ModuleType("botocore.exceptions")
        config.Config = Mock()
        errors.BotoCoreError = type("BotoCoreError", (Exception,), {})
        errors.ClientError = type("ClientError", (Exception,), {})
        boto3.Session = Mock()
        client = boto3.Session.return_value.client.return_value
        client.list_foundation_models.return_value = {"modelSummaries": [{"modelId": "vendor.model-v1:0"}]}
        paginator = client.get_paginator.return_value
        paginator.paginate.return_value = [
            {"inferenceProfileSummaries": [{"inferenceProfileId": "us.vendor.model-v1:0", "status": "ACTIVE"},
                                           {"inferenceProfileId": "inactive-profile", "status": "INACTIVE"}]},
        ]
        with patch.dict(sys.modules, {"boto3": boto3, "botocore": botocore, "botocore.config": config,
                                      "botocore.exceptions": errors}):
            self.assertEqual(discover_models({"kind": "bedrock", "aws_profile": "dev", "region": "us-east-1"},
                                             {}, 5), ["us.vendor.model-v1:0", "vendor.model-v1:0"])
        boto3.Session.assert_called_once_with(profile_name="dev", region_name="us-east-1")
        client.list_foundation_models.assert_called_once_with(byOutputModality="TEXT", byInferenceType="ON_DEMAND")
        client.close.assert_called_once()

    def test_discovery_does_not_follow_redirects_or_expose_error_bodies(self):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append((self.path, self.headers.get("Authorization")))
                if self.path == "/api/tags":
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(json.dumps({"models": [{"name": "gemma3:1b"}]}).encode())
                else:
                    self.send_response(302)
                    self.send_header("Location", "/modified/api/tags")
                    self.end_headers()
                    self.wfile.write(b"private provider information")

            def log_message(self, *_):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}"
                self.assertEqual(discover_models({"kind": "ollama", "endpoint": base}, {}, 2), ["gemma3:1b"])
                with self.assertRaises(ProviderError) as exc:
                    discover_models({"kind": "custom", "endpoint": base + "/v1"}, {"api_key": "dummy"}, 2)
                self.assertEqual(exc.exception.status_code, 302)
                self.assertNotIn("private", str(exc.exception))
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(requests, [("/api/tags", None), ("/v1/models", "Bearer dummy")])


if __name__ == "__main__":
    unittest.main()
