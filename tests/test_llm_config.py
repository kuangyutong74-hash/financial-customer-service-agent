import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.llm import DeepSeekClient, ModelError


class LlmConfigTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / ".env"

    def test_reads_project_env_file(self):
        self.path.write_text(
            '# local test only\nDEEPSEEK_API_KEY="offline-test-key"\n'
            'DEEPSEEK_MODEL=deepseek-v4-flash\n', encoding="utf-8-sig",
        )
        with patch.dict(os.environ, {}, clear=True):
            with patch("app.llm.DEFAULT_ENV_FILE", self.path, create=True):
                client = DeepSeekClient()
                self.assertEqual(client.api_key, "offline-test-key")
                self.assertEqual(client.model, "deepseek-v4-flash")

    def test_environment_has_priority(self):
        self.path.write_text('DEEPSEEK_API_KEY=file-test-key\nDEEPSEEK_MODEL=file-model\n', encoding="utf-8")
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "env-test-key", "DEEPSEEK_MODEL": "env-model"}, clear=True):
            with patch("app.llm.DEFAULT_ENV_FILE", self.path, create=True):
                client = DeepSeekClient()
                self.assertEqual(client.api_key, "env-test-key")
                self.assertEqual(client.model, "env-model")

    def test_missing_file_and_key_reports_configuration_error(self):
        with patch.dict(os.environ, {}, clear=True):
            with patch("app.llm.DEFAULT_ENV_FILE", self.path, create=True):
                with self.assertRaises(ModelError):
                    DeepSeekClient()


if __name__ == "__main__":
    unittest.main()
