#!/usr/bin/env python3
"""Stage the Windows-only tools in a transport ZIP (not a download)."""
import argparse
from pathlib import Path
import zipfile

from package_launcher import python_payload


def pack(out, stub, tcc, emitter):
    with zipfile.ZipFile(out, 'x', compression=zipfile.ZIP_DEFLATED) as z:
        z.write(stub, 'Play Bulletproof.exe')
        z.write(emitter, 'bin/windows-x64/allegrexrecomp.exe')
        python_payload(z.writestr, diagnostics=True)
        # Only the native x64 compiler and the inputs it needs to link DLLs.
        # No SDK, PDBs, example binaries or secondary 32-bit compiler.
        for rel in ['tcc.exe', 'libtcc.dll', 'lib/libtcc1-64.a', 'COPYING.txt',
                    *[p.relative_to(tcc) for p in sorted((tcc/'lib').glob('*.def'))],
                    *[p.relative_to(tcc) for p in sorted((tcc/'include').rglob('*.h'))]]:
            z.write(tcc/rel, (Path('vendor/tinycc-win64')/rel).as_posix())


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ('output_zip', 'launcher_exe', 'tcc_install', 'emitter'):
        ap.add_argument(name, type=Path)
    args = ap.parse_args()
    pack(args.output_zip, args.launcher_exe, args.tcc_install, args.emitter)
