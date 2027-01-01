import importlib.util
from pathlib import Path
import tempfile
import unittest

PATH = Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/lib/zenova/desktop_files.py"
spec = importlib.util.spec_from_file_location("desktop_files", PATH)
desktop_files = importlib.util.module_from_spec(spec)
spec.loader.exec_module(desktop_files)


class DesktopTransferTests(unittest.TestCase):
    def test_copy_and_move_preserve_contents(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            desktop = root / "Desktop"
            desktop.mkdir()
            folder = root / "Folder"
            folder.mkdir()
            (folder / "file.txt").write_text("hello")
            desktop_files.transfer("copy", desktop, [folder.as_uri()])
            self.assertEqual((desktop / "Folder/file.txt").read_text(), "hello")
            source = root / "other.txt"
            source.write_text("move")
            desktop_files.transfer("move", desktop, [source.as_uri()])
            self.assertFalse(source.exists())
            self.assertEqual((desktop / source.name).read_text(), "move")

    def test_rejects_collision_before_any_transfer(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            desktop = root / "Desktop"
            desktop.mkdir()
            a, b = root / "a", root / "b"
            a.write_text("a")
            b.write_text("b")
            (desktop / "b").write_text("existing")
            with self.assertRaises(ValueError):
                desktop_files.transfer("move", desktop, [a.as_uri(), b.as_uri()])
            self.assertTrue(a.exists())
            self.assertEqual((desktop / "b").read_text(), "existing")

    def test_rejects_recursive_copy(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            desktop = root / "Desktop"
            desktop.mkdir()
            with self.assertRaises(ValueError):
                desktop_files.transfer("copy", desktop, [root.as_uri()])


if __name__ == "__main__":
    unittest.main()
