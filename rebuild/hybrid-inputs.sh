#!/bin/bash
# Prepare one set of redistributable inputs for both builders. Run on Linux.
# Usage: bash rebuild/hybrid-inputs.sh NEW-DIRECTORY
set -euo pipefail
kit=$(cd "$(dirname "$0")/.." && pwd)
mkdir "$1"; cd "$1"; mkdir source-dist runtime-source toolkit
runtime=ppsspp-1.20.4.tar.xz
tool=caca7595251410ae7887aa209ba56397a835d0e1
tcc=d348a9a51d32cece842b7885d27a411436d7887b
fetch() { curl --fail --silent --show-error --location --retry 3 "$1" -o "$2"; echo "$3  $2" | sha256sum --check --strict; }
fetch "https://github.com/hrydgard/ppsspp/releases/download/v1.20.4/$runtime" "$runtime" 4de21db3105d9d81a465a8a7e78c68ee3c0e0bf6597d1c1d530f7555f3ad8b31
fetch "https://codeload.github.com/andyst-dev/psprecomp/tar.gz/$tool" toolkit.tgz 521f3a04c1855011ebb4a43be591c5fb497aea85f1bf26ca1b7e6a85fa0e8794
fetch "https://codeload.github.com/TinyCC/tinycc/tar.gz/$tcc" source-dist/tinycc-0.9.27.tar.gz f94573de2b9061473d4f40cbf9c8a8ea9ac64d9c7a4abf75b008d1401fcf3f96
# Keep the FFmpeg source and submodules supplied in the *release* tarball.
# Do not import unrelated prebuilt players, mobile frameworks, test discs or saves.
tar -xJf "$runtime" -C runtime-source --strip-components=1 --exclude='.git' \
    --exclude='ppsspp-1.20.4/pspautotests' --exclude='ppsspp-1.20.4/Tools/SaveTool' \
    --exclude='*.framework' --exclude='*.xcframework' --ignore-case \
    --exclude='*.cso' --exclude='*.iso' --exclude='*.ppst' --exclude='*.pmf' \
    --exclude='*.pbp' --exclude='*.prx' --exclude='*.elf' --exclude='boot.bin' --exclude='eboot.bin' \
    --exclude='*.exe' --exclude='*.dll' --exclude='*.dylib' --exclude='*.so' --exclude='*.so.*' \
    --exclude='*.a' --exclude='*.lib' --exclude='*.apk'
patch -F0 -d runtime-source -p1 < "$kit/rebuild/runtime.patch"
cmp runtime-source/Core/HLE/bp_abi.h "$kit/bridge/bp_abi.h"
cmp runtime-source/Core/HLE/bp_local_host.inc "$kit/bridge/host.inc"
printf '\n#define PPSSPP_WIN_VERSION_NO_UPDATE 1\n' >> runtime-source/Windows/win-version.h
printf '#define PPSSPP_GIT_VERSION_NO_UPDATE 1\nconst char *PPSSPP_GIT_VERSION = "1.20.4 AOT";\n' > runtime-source/git-version.cpp
test -f runtime-source/ffmpeg/configure; test -f runtime-source/LICENSE.TXT
# Assets ship once in runtime/assets, not twice in the same ZIP.
mv runtime-source/assets ./assets
tar -czf source-dist/runtime-assets.tar.gz assets
# Release archives can contain dangling links to omitted non-PC binaries. The
# portable source pack is consumed on Windows too (no symlink privileges needed).
find runtime-source -xtype l -delete
XZ_OPT='-T2 -2' tar --dereference --hard-dereference -cJf source-dist/runtime-source.tar.xz runtime-source

tar -xzf toolkit.tgz --strip-components=1 -C toolkit
patch -F0 -d toolkit -p1 < "$kit/rebuild/psprecomp.patch"
diff -r toolkit/include/psprecomp "$kit/toolkit/include/psprecomp"
tar -czf source-dist/toolkit.tar.gz toolkit
