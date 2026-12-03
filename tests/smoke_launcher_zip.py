#!/usr/bin/env python3
"""Smoke-test an extracted launcher GUI (Windows desktop or Linux under Xvfb)."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

# Executed by the interpreter that a user would run, not a source-tree import.
GUI = '''
import runpy, tkinter as tk
from pathlib import Path
mod = runpy.run_path('launcher/campaign.py')
win = tk.Tk()
win.withdraw()
if Path('Play Bulletproof.exe').is_file():
    for key in ('tcl_library', 'tk_library'):
        lib = Path(str(win.tk.getvar(key))).resolve()
        assert lib.is_relative_to(Path('vendor/python-win64').resolve()), f'{key} outside the ZIP: {lib}'
app = mod['App'](win)
win.update_idletasks()
assert app.photo is not None
assert str(app.b_play['state']) == 'disabled'
assert 'Launcher only' in app.play_status.cget('text')
app.close()
assert Path('Play-Data/campaign-launcher.json').is_file()
'''


def smoke(archive):
    with tempfile.TemporaryDirectory(prefix='Launcher test é ') as tmp:
        with zipfile.ZipFile(archive) as z:
            z.extractall(tmp)
        root = Path(tmp)/'Bulletproof Launcher'
        env = {k: v for k, v in os.environ.items() if not k.startswith(('PYTHON', 'TCL_', 'TK_'))}
        exe = root/'Play Bulletproof.exe'
        python = sys.executable
        if exe.is_file():
            python = root/'vendor/python-win64/python.exe'
            env['PATH'] = str(Path(os.environ['SystemRoot'])/'System32')
        def run(args):
            subprocess.run(args, cwd=root, env=env, check=True, timeout=30)
        run([python, '-B', 'play.py', '--help'])
        run([python, '-B', '-c', GUI])
        if exe.is_file():
            # The stub's one-argument path invokes the *bundled* pythonw + play.py.
            run([exe, '--help'])
        print('Extracted launcher OK:', archive.name)


if __name__ == '__main__':
    smoke(Path(sys.argv[1]))
