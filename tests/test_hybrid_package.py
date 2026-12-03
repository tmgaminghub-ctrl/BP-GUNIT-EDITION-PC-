"""A source checkout or a launcher ZIP is not sufficient to publish a play kit."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'rebuild'))
import package


class TestHybridPackage(unittest.TestCase):
    def test_requires_tools_sources_and_hosts_and_ignores_player_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in [*package.ROOT_FILES, *package.REQUIRED, 'Play-Data/native/private.dll']:
                p = root/name; p.parent.mkdir(parents=True, exist_ok=True); p.touch()
            self.assertNotIn(root/'Play-Data/native/private.dll', package.files(root))
            for name in ('bin/windows-x64/allegrexrecomp.exe', 'vendor/tinycc-linux-x64/tcc',
                         'source/runtime-source.tar.xz', 'runtime/PPSSPPSDL', 'runtime/PPSSPPWindows64.exe'):
                with self.subTest(name=name):
                    (root/name).unlink()
                    with self.assertRaisesRegex(ValueError, 'Missing'): package.files(root)
                    (root/name).touch()
            for name in ('runtime/assets/test.PPST', 'vendor/BOOT.BIN', 'bin/SAVEDATA/icon.png',
                         'toolkit/engine-leaves.so', 'guide/disc.ISO'):
                with self.subTest(name=name):
                    p = root/name; p.parent.mkdir(parents=True, exist_ok=True); p.touch()
                    with self.assertRaisesRegex(ValueError, 'Unexpected'): package.files(root)
                    p.unlink()


if __name__ == '__main__':
    unittest.main()
