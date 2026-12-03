#!/usr/bin/env python3
"""Prepare a Windows-friendly MSBuild *input* ZIP from the same patched tree.
The complete corresponding source remains in runtime-source.tar.xz. Omitting
large, non-PC test/resource trees here avoids expanding thousands of unused
files on NTFS. All project sources are unmodified copies.
"""
from pathlib import Path
import os
import sys
import zipfile

root, output = map(Path, sys.argv[1:])
with zipfile.ZipFile(output, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=2) as z:
    for name in ('ppsspp_config.h', 'git-version.cpp'):
        z.write(root/name, name)
    for rel in ('Common','Core','GPU','UI','Windows','headless','unittest','ext','icons','ffmpeg/Windows/x86_64'):
        for directory, dirs, files in os.walk(root/rel):
            if Path(directory) == root/'ext/SPIRV-Cross':
                dirs[:] = [d for d in dirs if d != 'reference' and not d.startswith('shaders')]
            if Path(directory) == root/'ext/glslang':
                dirs[:] = [d for d in dirs if d != 'Test']
            for name in files:
                p = Path(directory)/name
                z.write(p, p.relative_to(root).as_posix())
