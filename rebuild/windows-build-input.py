#!/usr/bin/env python3
"""Make a transport ZIP (not the source distribution) for Visual Studio.
Keep the complete project tree: some common PC translation units include
platform headers such as android/jni/app-android.h. Only omit non-Win64
FFmpeg sources and two shader test corpora here, not in corresponding source.
"""
import os
from pathlib import Path
import sys
import zipfile


def pack(root, output):
    with zipfile.ZipFile(output, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=2) as z:
        for tree in (root, root.parent/'assets'):
            for directory, dirs, files in os.walk(tree):
                path = Path(directory)
                if path == root/'ffmpeg':
                    dirs[:] = ['Windows']; continue
                if path == root/'ffmpeg/Windows':
                    dirs[:] = ['x86_64']; continue
                if path == root/'ext/SPIRV-Cross':
                    dirs[:] = [d for d in dirs if d != 'reference' and not d.startswith('shaders')]
                if path == root/'ext/glslang':
                    dirs[:] = [d for d in dirs if d != 'Test']
                for name in files:
                    p = path/name
                    rel = p.relative_to(tree) if tree == root else Path('assets') / p.relative_to(tree)
                    z.write(p, rel.as_posix())


if __name__ == '__main__':
    pack(*map(Path, sys.argv[1:]))
