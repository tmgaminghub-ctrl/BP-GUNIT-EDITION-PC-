#!/bin/bash
# Assemble a full kit on Ubuntu x86-64 using verified workflow products.
# Usage: bash rebuild/hybrid-stage.sh INPUTS/ LINUX-HOST/ WINDOWS-HOST/ WIN-TOOLS.zip OUT/
set -euo pipefail
kit=$(cd "$(dirname "$0")/.." && pwd)
inputs=$(realpath "$1"); linux=$(realpath "$2"); windows=$(realpath "$3"); tools=$(realpath "$4")
mkdir -p "$5"; out=$(realpath "$5"); work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
stage=$work/stage
mkdir -p "$stage"; cd "$work"
# Only committed project files, never a player's profile or a developer's working tree.
git -C "$kit" archive HEAD | tar -xf - -C "$stage"
mkdir -p "$stage"/{source,runtime,vendor/source,bin/{linux-x64,windows-x64}}
cp "$inputs/runtime-source.tar.xz" "$stage/source/"
tar -xzf "$inputs/runtime-assets.tar.gz" -C "$stage/runtime"
tar -xzf "$inputs/toolkit.tar.gz" -C "$stage"
install -m 755 "$linux/PPSSPPSDL" "$stage/runtime/PPSSPPSDL"
install -m 755 "$windows/PPSSPPWindows64.exe" "$stage/runtime/PPSSPPWindows64.exe"
cp "$linux/linux-libraries.txt" "$stage/rebuild/"
unzip -q "$tools" -d "$stage"
chmod +x "$stage/Play on Linux.sh"

# Both emitter executables come from the very toolkit source included in the ZIP.
export CMAKE_POLICY_VERSION_MINIMUM=3.5
cmake -S "$stage/toolkit" -B emit -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build emit --parallel 4
ctest --test-dir emit --output-on-failure
install -s emit/tools/allegrexrecomp/allegrexrecomp "$stage/bin/linux-x64/"
cmake -S "$stage/toolkit" -B emit-win -G Ninja -DCMAKE_SYSTEM_NAME=Windows \
    -DCMAKE_C_COMPILER=x86_64-w64-mingw32-gcc -DCMAKE_BUILD_TYPE=Release -DCMAKE_EXE_LINKER_FLAGS=-static
cmake --build emit-win --target allegrexrecomp --parallel 4
install emit-win/tools/allegrexrecomp/allegrexrecomp.exe "$stage/bin/windows-x64/"
x86_64-w64-mingw32-strip "$stage/bin/windows-x64/allegrexrecomp.exe"

# Linux uses the bundled compiler for freestanding PIC objects + the system ld.
# It doesn't need libtcc1 or the optional bounds-checking runtime to do this.
cp "$inputs/tinycc-0.9.27.tar.gz" "$stage/vendor/source/"
mkdir tcc-src; tar xzf "$inputs/tinycc-0.9.27.tar.gz" -C tcc-src --strip-components=1
(cd tcc-src && ./configure --triplet=x86_64-linux-gnu && make -j2 tcc)
tcc=$stage/vendor/tinycc-linux-x64
mkdir -p "$tcc"; install -s tcc-src/tcc "$tcc/"; cp -r tcc-src/include "$tcc/"; cp tcc-src/COPYING "$tcc/COPYING.txt"

archive=Bulletproof-Hybrid-PC-x64.zip
python3 -B "$stage/rebuild/package.py" "$stage" "$out/$archive"
(cd "$out" && sha256sum "$archive" > SHA256SUMS.txt)
