"""Phase 1 smoke tests verifying project structure and configuration defaults."""

import importlib
from pathlib import Path
import unittest

from src.config import PROJECT_ROOT, get_settings


class TestProjectStructure(unittest.TestCase):
    """Verify the repository layout and baseline configuration."""

    def test_required_directories_exist(self) -> None:
        expected_dirs = [
            "src",
            "src/ocr_engine",
            "src/extraction",
            "src/validation",
            "src/security",
            "src/database",
            "app",
            "datasets",
            "datasets/sample",
            "notebooks",
            "models",
            "tests",
            "docs",
        ]
        for rel_path in expected_dirs:
            full_path = PROJECT_ROOT / rel_path
            self.assertTrue(full_path.is_dir(), f"Missing directory: {rel_path}")

    def test_required_phase1_files_exist(self) -> None:
        expected_files = [
            "README.md",
            ".gitignore",
            ".env.example",
            "src/config.py",
            "datasets/dataset_info.md",
        ]
        for rel_path in expected_files:
            full_path = PROJECT_ROOT / rel_path
            self.assertTrue(full_path.is_file(), f"Missing file: {rel_path}")

    def test_packages_importable(self) -> None:
        packages = [
            "src",
            "src.ocr_engine",
            "src.extraction",
            "src.validation",
            "src.security",
            "src.database",
            "app",
            "tests",
        ]
        for pkg in packages:
            module = importlib.import_module(pkg)
            self.assertIsNotNone(module)

    def test_settings_defaults(self) -> None:
        settings = get_settings()
        self.assertEqual(settings.api_port, 8000)
        self.assertEqual(settings.max_file_size_mb, 10)
        self.assertEqual(settings.max_file_size_bytes, 10 * 1024 * 1024)
        self.assertEqual(settings.allowed_extensions, ("jpg", "jpeg", "png", "pdf"))
        self.assertIsInstance(settings.database_path, Path)
        self.assertTrue(settings.database_path.is_absolute())


if __name__ == "__main__":
    unittest.main()
