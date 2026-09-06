"""Unit tests for application configuration."""

import unittest
from src.config import Settings, settings


class TestConfig(unittest.TestCase):

    def test_settings_loaded(self):
        """Verify that settings load defaults or environment variables."""
        self.assertEqual(settings.whisper_model, "base")
        self.assertTrue(any(settings.ollama_model.startswith(prefix) for prefix in ["llama3", "llama3.2"]))
        self.assertEqual(settings.server_port, 8000)
        self.assertTrue(settings.debug)
        self.assertIn("sqlite3", settings.sqlite_db_path)

    def test_custom_settings_instantiation(self):
        """Verify that custom settings can be instantiated."""
        custom = Settings(whisper_model="tiny", ollama_model="llama3.2:latest")
        self.assertEqual(custom.whisper_model, "tiny")
        self.assertEqual(custom.ollama_model, "llama3.2:latest")


if __name__ == "__main__":
    unittest.main()
