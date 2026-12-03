# Milestone A: whole functions and VFPU data moves

**Status: opt-in, tested on synthetic code.** We can now measure how many complete engine routines the new selector adds on one verified disc and audit the first calls to them. **No owner disc or mission was available for this run.** The recorded **84,768 / 199,087** engine positions are the [older scalar hybrid result](PLAYTEST.md), not coverage for this profile. The campaign still requires PPSSPP.

## What the profile admits

| Complete routine contains | Default selector | `--milestone-a` |
|---|---|---|
| Previously admitted scalar operations | Admit | Admit |
| `lwl`, `lwr`, `swl`, `swr` (partial-word loads/stores) | Decline | Use the little-endian word-merge helpers with the host's memory callbacks |
| `mfv`, `mtv` (GPR ↔ scalar VFPU data register) | Decline | Copy 32 **bits**; do not apply or consume a prefix |
| VFPU arithmetic, prefixes, control-register moves, vector memory operations | Decline | Decline |

Both profiles require a bounded, contiguous routine ending with `jr $ra` and its delay slot. They exclude branches, calls, traps and writes to `$ra`. Short instruction spans remain scalar. The experimental module uses a separate cache and `bp_link_v3`; a v2-only host cannot run it. The updated host still accepts scalar v2 modules.

## Evidence without the game

- **Selection:** On a synthetic ELF the real patched emitter and default selector selected **1 whole / 3 positions**. The experimental selector selected **3 wholes / 14 positions**, including 5 VFPU data-move positions. In a second fixture, four scalar positions in the merge routine were *already* a selected span: scalar **7** positions → experimental **18**, with **2 more whole routines, 11 new positions and 4 span-to-whole positions**. The latter four must not be counted as new coverage.
- **Generated code:** The first fixture passed **21/21** GPR, raw VFPU lane and memory comparisons against an independent reference with both GCC and TinyCC on Linux x86-64. Cases include all byte alignments, register aliasing, `$zero`, NaN payloads and a move in a return delay slot. The patched toolkit passed its 10 CTest suites.
- **Bridge and interpreter:** The Linux harness links the real bridge and PPSSPP 1.20.4 instruction handlers, using synthetic instruction memory, RAM, title metadata and replacement dispatch. Across four alignments it made **24 calls, 12 first-call audits, 16 calls to newly admitted routines, zero mismatches or invalid accesses**. The launcher accepted the bridge's completed logs. This exercises exact matching and both the shadow and direct native paths, **not** a player boot, timing test or mission.
- **Negative controls:** Changing just the VFPU leaf's delay-slot word prevented its installation; the merge-only promotion still ran and audited with `vfpu_calls=0`. Deliberately flipping one lane bit that was never copied back to a GPR caused quarantine. The bridge retained the interpreter state on both calls, and the launcher rejected that log.

### Reproduce without a disc

With Python 3.11+ and a C compiler, `python3 -B -m unittest discover -s tests -v` runs the synthetic suite. To include the real emitter and PPSSPP handlers on Linux, with Git, `patch`, CMake and a C++17 compiler, run from this checkout:

```sh
root=$PWD
work=$(mktemp -d)
git clone -q https://github.com/andyst-dev/psprecomp "$work/toolkit"
git -C "$work/toolkit" checkout -q caca7595251410ae7887aa209ba56397a835d0e1
patch -F0 -d "$work/toolkit" -p1 < "$root/rebuild/psprecomp.patch"
cmake -S "$work/toolkit" -B "$work/build" -DCMAKE_BUILD_TYPE=Release
cmake --build "$work/build" --parallel 2
ctest --test-dir "$work/build" --output-on-failure
export BP_TEST_EMITTER="$work/build/tools/allegrexrecomp/allegrexrecomp"
git clone -q --depth 1 --branch v1.20.4 https://github.com/hrydgard/ppsspp "$work/ppsspp"
test "$(git -C "$work/ppsspp" rev-parse HEAD)" = fa50bb1976065c4f8b1b47af227d367fe9771555
BP_TEST_PPSSPP="$work/ppsspp" python3 -B -m unittest discover -s tests -v
```

## Measure your disc: no player required

Use the scripts from this checkout, the **rebuilt emitter** above and your own unmodified `ULUS10128` v1.02 ISO or CISO v1. Run locally; do not upload the disc.

```sh
disc='/path/to/your/disc.iso'
python3 -B tools/measure_milestone_a.py "$disc" --emitter "$BP_TEST_EMITTER"
```

The command checks the boot and support modules, hashes **every logical sector**, relocates the verified boot, emits once in a temporary directory, and runs the same two selection plans the compiler uses. It doesn't install a module, change launcher settings or run the game. Success writes aggregate JSON to stdout (progress to stderr); you can redirect stdout to a file outside the checkout. The report includes disc, boot and emitter hashes, not paths, instructions or addresses.

Read `delta.whole_routines` alongside `delta.net_positions` (positions gained minus positions lost) and `delta.span_to_whole_positions`. `milestone_a.vfpu_whole` and `vfpu_move_positions` are the data-move subset. The denominator is the engine's `.text`, **not the whole campaign or play time**. `live_audit: null` is intentional: a selection is not an installation or a call.

## Audit a mission locally

Use a staged kit with **this branch's scripts and headers**, the same rebuilt emitter in `bin/linux-x64/` (or `bin/windows-x64/`), and a [rebuilt PPSSPP host](../rebuild/BUILDING.md) with the current `rebuild/runtime.patch`. For already-patched source from an older kit, refresh the bridge with `python3 bridge/patch_runtime.py /path/to/runtime-source` **before** rebuilding. The released player alone cannot run a v3 audit.

```sh
data='/path/to/scratch-profile'   # separate saves, cache and logs
python3 -B play.py --milestone-a --build-only --data "$data" "$disc"
python3 -B tests/check_local_native.py "$data/native/linux-x64/milestone-a/engine-leaves.so"
python3 -B play.py --milestone-a --verify-full --data "$data" "$disc"
```

On Windows use the kit's Python and `native/windows-x64/milestone-a/engine-leaves.dll`. Only load native modules you built yourself. The measurement command doesn't save a launcher verification receipt: use `--verify-full` on the first live run. Later runs can reuse that profile's still-matching receipt. First-call auditing is forced for this profile; omit `--milestone-a` to return to the normal launcher settings and cache.

1. Enter a known mission (for example **New Game → Skip Tutorial → Industrial District**), note the mission/action you actually saw, and exit normally. A boot or a menu stop is not a mission observation.
2. In the log under `<data>/logs/`, `attach` reports exact word matches: `promoted_whole` includes both merge-only and VFPU-containing routines. On `stop`, `promoted_calls` is calls to those routines; `promoted_distinct` is how many different ones ran; `promoted_audited` is how many received a first-call check. `vfpu_calls` is **calls to routines containing moves**, not a count of individual VFPU instructions.
3. The launcher requires a completed audited boot, at least one promotion installed **and reached**, first-call checks on all reached entries, and zero mismatches, invalid accesses or quarantines. An installation alone, a partial log or a run reaching only older scalar code does not pass. A merge-only run can pass but is not VFPU execution evidence. Counts are cumulative from boot to exit; by themselves they cannot identify the mission or which calls happened inside it.

For a progress report, share the **static JSON**, platform, observed mission/action and **aggregate attach/stop counts only**. Do not share the disc, generated code, module or saves. Use those results to choose the next whole-function lowering; vector arithmetic still needs prefix, lane-alias and rounding semantics. The six support modules, renderer and kernel/services are separate [roadmap items](UPSTREAM.md).
