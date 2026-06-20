import unittest
import tempfile
from pathlib import Path
from datetime import datetime
from modules.indexing.orchestration.application.discoverer import FileDiscoverer

class TestFileDiscoverer(unittest.TestCase):
    def setUp(self):
        # Create a temporary directory structure for testing
        self.test_dir = tempfile.TemporaryDirectory()
        self.root_path = Path(self.test_dir.name)

        # Create some files and directories
        # Supported extensions default: pdf, docx, pptx, txt, csv, md
        self.pdf_file = self.root_path / "document.pdf"
        self.pdf_file.touch()

        self.txt_file = self.root_path / "notes.txt"
        self.txt_file.touch()

        # Unsupported extension
        self.png_file = self.root_path / "image.png"
        self.png_file.touch()

        # Hidden file
        self.hidden_file = self.root_path / ".ignored_file.txt"
        self.hidden_file.touch()

        # Subdirectory (not ignored)
        self.sub_dir = self.root_path / "projects"
        self.sub_dir.mkdir()
        self.sub_pdf = self.sub_dir / "project_doc.pdf"
        self.sub_pdf.touch()

        # Ignored subdirectory
        self.ignored_dir = self.root_path / "node_modules"
        self.ignored_dir.mkdir()
        self.ignored_pdf = self.ignored_dir / "package_doc.pdf"
        self.ignored_pdf.touch()

        # Hidden subdirectory
        self.hidden_dir = self.root_path / ".git"
        self.hidden_dir.mkdir()
        self.hidden_pdf = self.hidden_dir / "git_doc.pdf"
        self.hidden_pdf.touch()

    def tearDown(self):
        self.test_dir.cleanup()

    def test_default_recursive_discovery(self):
        discoverer = FileDiscoverer()
        results = discoverer.discover(self.root_path, recursive=True)
        
        # Should find: document.pdf, notes.txt, projects/project_doc.pdf
        # Should NOT find: image.png (unsupported), .ignored_file.txt (hidden), node_modules/package_doc.pdf (ignored), .git/git_doc.pdf (hidden dir)
        discovered_paths = {r["path"] for r in results}
        
        self.assertEqual(len(discovered_paths), 3)
        self.assertIn(str(self.pdf_file.resolve()), discovered_paths)
        self.assertIn(str(self.txt_file.resolve()), discovered_paths)
        self.assertIn(str(self.sub_pdf.resolve()), discovered_paths)
        self.assertNotIn(str(self.png_file.resolve()), discovered_paths)
        self.assertNotIn(str(self.hidden_file.resolve()), discovered_paths)
        self.assertNotIn(str(self.ignored_pdf.resolve()), discovered_paths)
        self.assertNotIn(str(self.hidden_pdf.resolve()), discovered_paths)

    def test_non_recursive_discovery(self):
        discoverer = FileDiscoverer()
        results = discoverer.discover(self.root_path, recursive=False)
        
        # Should find: document.pdf, notes.txt
        # Should NOT find: projects/project_doc.pdf
        discovered_paths = {r["path"] for r in results}
        
        self.assertEqual(len(discovered_paths), 2)
        self.assertIn(str(self.pdf_file.resolve()), discovered_paths)
        self.assertIn(str(self.txt_file.resolve()), discovered_paths)
        self.assertNotIn(str(self.sub_pdf.resolve()), discovered_paths)

    def test_custom_extensions(self):
        discoverer = FileDiscoverer(supported_extensions={"png"})
        results = discoverer.discover(self.root_path, recursive=True)
        
        discovered_paths = {r["path"] for r in results}
        self.assertEqual(len(discovered_paths), 1)
        self.assertIn(str(self.png_file.resolve()), discovered_paths)

    def test_not_ignore_hidden(self):
        discoverer = FileDiscoverer(ignore_hidden=False)
        results = discoverer.discover(self.root_path, recursive=True)
        
        discovered_paths = {r["path"] for r in results}
        # pdf, txt, project_doc.pdf, and .ignored_file.txt should be discovered (total 4)
        self.assertIn(str(self.hidden_file.resolve()), discovered_paths)

    def test_custom_ignored_directories(self):
        discoverer = FileDiscoverer(ignored_directories={"projects"})
        results = discoverer.discover(self.root_path, recursive=True)
        
        discovered_paths = {r["path"] for r in results}
        # should ignore projects/project_doc.pdf, but now node_modules/package_doc.pdf will be found!
        self.assertNotIn(str(self.sub_pdf.resolve()), discovered_paths)
        self.assertIn(str(self.ignored_pdf.resolve()), discovered_paths)

    def test_invalid_path_raises(self):
        discoverer = FileDiscoverer()
        with self.assertRaises(FileNotFoundError):
            discoverer.discover(self.root_path / "non_existent_directory")

    def test_file_metadata_structure(self):
        discoverer = FileDiscoverer()
        results = discoverer.discover(self.root_path, recursive=False)
        
        self.assertTrue(len(results) > 0)
        metadata = results[0]
        
        self.assertIn("path", metadata)
        self.assertIn("name", metadata)
        self.assertIn("extension", metadata)
        self.assertIn("size_bytes", metadata)
        self.assertIn("last_modified", metadata)
        self.assertIn("created_at", metadata)
        
        # Check type correctness
        self.assertIsInstance(metadata["path"], str)
        self.assertIsInstance(metadata["name"], str)
        self.assertIsInstance(metadata["extension"], str)
        self.assertIsInstance(metadata["size_bytes"], int)
        self.assertIsInstance(metadata["last_modified"], str)
        self.assertIsInstance(metadata["created_at"], str)

if __name__ == "__main__":
    unittest.main()
