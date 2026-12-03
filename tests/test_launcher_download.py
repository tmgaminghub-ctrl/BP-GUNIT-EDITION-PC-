"""Release archive checks. No network, Tk display, player or disc needed."""
import contextlib
import hashlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'rebuild'))
sys.path.insert(0, str(ROOT/'launcher'))
import package_launcher as pkg
from campaign_store import player_issue


class TestLauncherDownload(unittest.TestCase):
    def test_archive_checksum_and_extracted_entrypoint(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            root = Path(tmp)
            pkg.build(root)
            archive = root/pkg.PORTABLE
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            self.assertEqual((root/'SHA256SUMS.txt').read_text(), f'{digest}  {pkg.PORTABLE}\n')
            pkg.build(root)
            self.assertEqual(hashlib.sha256(archive.read_bytes()).hexdigest(), digest)
            with zipfile.ZipFile(archive) as z:
                expected = {*pkg.COMMON, 'START HERE.txt', 'Play on Linux.sh', 'Play on Windows.cmd'}
                self.assertEqual(set(z.namelist()), {pkg.FOLDER + name for name in expected})
                z.extractall(root/'Extraction with spaces')
            kit = root/'Extraction with spaces'/pkg.FOLDER
            self.assertIn('Launcher only', player_issue(kit, 'hybrid'))
            subprocess.run([sys.executable, '-I', '-B', kit/'play.py', '--help'], cwd=root,
                           stdout=subprocess.DEVNULL, check=True)

    def test_modes_distinguish_runtime_and_hybrid(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = Path(tmp)
            (kit/'runtime').mkdir()
            (kit/'runtime/PPSSPPWindows64.exe').touch()
            self.assertEqual(player_issue(kit, 'compat', windows=True), '')
            self.assertIn('complete built kit', player_issue(kit, 'hybrid', windows=True))
            self.assertIn('PPSSPPSDL', player_issue(kit, 'compat', windows=False))
            for name in ('bin/windows-x64/allegrexrecomp.exe', 'bridge/bp_abi.h',
                         'toolkit/include/psprecomp/recomp_rt.h', 'vendor/tinycc-win64/tcc.exe'):
                p = kit/name; p.parent.mkdir(parents=True); p.touch()
            self.assertEqual(player_issue(kit, 'hybrid', windows=True), '')


if __name__ == '__main__':
    unittest.main(verbosity=2)
