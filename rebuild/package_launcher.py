#!/usr/bin/env python3
"""Build launcher-only release assets. No staged player, disc, or Play-Data required.

python rebuild/package_launcher.py OUTPUT_DIR [--windows-stub BUILT_EXE]
The Windows option also needs a clean official x64 CPython 3.13 installation with Tk.
"""
import argparse
import hashlib
import os
from pathlib import Path
import platform
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
FOLDER = 'Bulletproof Launcher/'
PORTABLE = 'Bulletproof-Launcher-Python.zip'
WINDOWS = 'Bulletproof-Launcher-Windows-x64.zip'
# List individual project files. Never walk the checkout or an installed kit.
COMMON = ('LICENSE.txt', 'play.py', 'launcher/campaign.py', 'launcher/campaign_store.py',
          'launcher/art/yard.png', 'launcher/art/bulletproof.ico', 'tools/disc.py',
          'tools/prx.py', 'tools/emitter.py', 'tools/leaves.py')


def add(z, name, data, executable=False):
    info = zipfile.ZipInfo(FOLDER + name, (2000, 1, 1, 0, 0, 0))
    info.create_system = 3
    info.external_attr = (0o100755 if executable else 0o100644) << 16
    z.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=7)


def python_payload(put, *, diagnostics=False):
    if sys.platform != 'win32' or platform.machine().lower() != 'amd64' or sys.version_info[:2] != (3, 13) or sys.maxsize <= 2**32:
        raise ValueError('Build the Windows download with official Windows x64 CPython 3.13 with Tcl/Tk.')
    base = Path(sys.base_prefix)
    prefix = 'vendor/python-win64/'  # matches launcher/windows.c

    def include(rel):
        path = base / rel
        if not path.is_file() or path.is_symlink():
            raise ValueError(f'Missing or linked CPython component: {rel}')
        put(prefix + rel, path.read_bytes())

    for rel in ('LICENSE.txt', 'python.exe', 'pythonw.exe', 'python3.dll', 'python313.dll',
                'vcruntime140.dll', 'DLLs/_tkinter.pyd', 'DLLs/tcl86t.dll', 'DLLs/tk86t.dll',
                'DLLs/zlib1.dll', 'DLLs/select.pyd', 'DLLs/unicodedata.pyd'):
        include(rel)
    if diagnostics:
        # Hybrid kits can run the offline native-code differential with ctypes.
        include('DLLs/_ctypes.pyd')
        include('DLLs/libffi-8.dll')
    # In some CPython patch releases these modules are built in, in others DLLs.
    for rel in ('vcruntime140_1.dll', 'DLLs/_uuid.pyd', 'DLLs/zlib.pyd', 'DLLs/_sha2.pyd'):
        if (base/rel).is_file():
            include(rel)
    # Restrict imports to the private distribution. No user site or global install.
    put(prefix + 'python313._pth', b'Lib\r\nDLLs\r\n.\r\n')
    put(prefix + 'VERSION.txt', (platform.python_version() + '\n').encode())
    # Copy the pure standard library, not third-party packages from the build runner.
    skip = {'site-packages', '__pycache__', 'test', 'tests', 'ensurepip', 'idlelib', 'turtledemo', 'venv'}
    for directory, dirs, files in os.walk(base/'Lib'):
        dirs[:] = sorted(set(dirs) - skip)
        for name in sorted(files):
            if name.endswith('.py') and name not in ('sitecustomize.py', 'usercustomize.py'):
                include((Path(directory)/name).relative_to(base).as_posix())
    # Some CPython installs put these notices in the installer, not the script
    # library directories. Supply the exact CPython binary-deps release notices
    # only if they match the bundled interpreter's actual Tcl/Tk patch levels.
    import tkinter
    win = tkinter.Tk()
    try:
        versions = {name: win.tk.getvar(name + '_patchLevel') for name in ('tcl', 'tk')}
    finally:
        win.destroy()
    # tcl8/ holds shared packages (notably msgcat) used by Tk's native dialogs.
    for lib in ('tcl8', 'tcl8.6', 'tk8.6'):
        folder = base/'tcl'/lib
        if lib != 'tcl8' and not (folder/'license.terms').is_file():
            name = lib.split('8', 1)[0]
            if versions[name] != '8.6.15':
                raise ValueError(f'Missing license for {name} {versions[name]}')
            notice = ROOT/'guide/notices'/f'{name}-8.6.15.txt'
            put(prefix + f'tcl/{lib}/license.terms', notice.read_bytes())
        for path in sorted(folder.rglob('*')):
            if path.is_file() and 'demos' not in path.relative_to(folder).parts:
                include(path.relative_to(base).as_posix())


def archive(root, dest, stub=None):
    def source(name):
        path = root/name
        if path.resolve() != root.resolve()/name or not path.is_file():
            raise ValueError(f'Missing or linked launcher input: {name}')
        data = path.read_bytes()
        return data if path.suffix in ('.png', '.ico') else data.replace(b'\r\n', b'\n')

    with zipfile.ZipFile(dest, 'w') as z:
        for name in COMMON:
            add(z, name, source(name))
        add(z, 'START HERE.txt', source('rebuild/launcher-download.txt'))
        if stub is None:
            add(z, 'Play on Linux.sh', source('Play on Linux.sh'), True)
            cmd = source('launcher/start-windows.cmd')
            add(z, 'Play on Windows.cmd', cmd.replace(b'\n', b'\r\n'))
        else:
            add(z, 'Play Bulletproof.exe', stub.read_bytes(), True)
            python_payload(lambda name, data: add(z, name, data))
    with zipfile.ZipFile(dest) as z:
        if z.testzip() is not None:
            raise ValueError('Launcher archive failed CRC verification')


def build(out, stub=None):
    out.mkdir(parents=True, exist_ok=True)
    # Only publish complete archives. Never overwrite older assets if a build fails.
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp)
        names = [PORTABLE] if stub is None else [PORTABLE, WINDOWS]
        sums = []
        for name in names:
            path = stage/name
            archive(ROOT, path, stub if name == WINDOWS else None)
            with path.open('rb') as f:
                sums.append(f'{hashlib.file_digest(f, "sha256").hexdigest()}  {name}\n')
        (stage/'SHA256SUMS.txt').write_bytes(''.join(sums).encode('ascii'))
        for name in [*names, 'SHA256SUMS.txt']:
            (stage/name).replace(out/name)
        print(''.join(sums), end='')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output_dir', type=Path)
    parser.add_argument('--windows-stub', type=Path)
    args = parser.parse_args()
    build(args.output_dir, args.windows_stub)
