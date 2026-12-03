#!/usr/bin/env python3
"""Compare scalar and milestone-A selection on your fully verified local USA v1.02 disc.
Writes aggregate JSON to stdout. Does not build a module, load native code from the
image, launch PPSSPP, or touch launcher settings. Use only an emitter you trust.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'launcher'))
import campaign_store as cs
from emitter import emit_engine
from leaves import select_local, selection_counts
from prx import BASE, BOOT_HASH, ENGINE_TEXT_WORDS, prepare


def compare(source, header, fixed, text_words):
    """Use the actual compiler plans. Count each .text position once per profile."""
    def footprint(extended):
        _, entries = select_local(source, header, fixed, milestone_a=extended)
        marks = bytearray(text_words)  # 0: not selected, 1: whole, 2: span
        for entry in entries:
            start = (entry.addr - BASE) // 4
            end = start + len(entry.words)
            if start < 0 or end > text_words or any(marks[start:end]):
                raise ValueError('Overlapping or out-of-text selection')
            marks[start:end] = bytes([2 if entry.span else 1]) * len(entry.words)
        return {**selection_counts(entries), 'selected_positions': text_words - marks.count(0)}, marks

    baseline, before = footprint(False)
    milestone, after = footprint(True)
    gained = sum(old == 0 and new != 0 for old, new in zip(before, after))
    lost = sum(old != 0 and new == 0 for old, new in zip(before, after))
    return {'text_positions': text_words, 'scalar': baseline, 'milestone_a': milestone,
            'delta': {'whole_routines': milestone['leaves'] - baseline['leaves'],
                      'positions_gained': gained, 'positions_lost': lost, 'net_positions': gained - lost,
                      'span_to_whole_positions': sum(old == 2 and new == 1 for old, new in zip(before, after))}}


def measure(image, tool):
    image = image.expanduser().resolve(strict=True)
    tool = tool.expanduser().resolve()
    if not tool.is_file() or not os.access(tool, os.X_OK):
        raise ValueError('Supply --emitter /path/to/the/rebuilt/allegrexrecomp (see guide/MILESTONE-A.md).')
    print('Verifying the complete disc image read-only...', file=sys.stderr, flush=True)
    boot, verification = cs.verified_boot(image)
    fixed, *_ = prepare(boot)
    with tool.open('rb') as f:
        emitter_sha = hashlib.file_digest(f, 'sha256').hexdigest()
    with tempfile.TemporaryDirectory(prefix='bp-measure-') as scratch:
        print('Emitting once and comparing both selectors...', file=sys.stderr, flush=True)
        source, header = emit_engine(tool, fixed, Path(scratch))
        result = compare(source, header, fixed, ENGINE_TEXT_WORDS)
    # Explicit allowlist: no paths, title words, C, register contents or offsets.
    return {'measurement': 'static-selection', 'disc_id': cs.DISC_ID, 'revision': cs.VERSION,
            'logical_disc_sha256': verification['sha256'], 'boot_sha256': BOOT_HASH,
            'emitter_sha256': emitter_sha, **result, 'live_audit': None}


def main():
    bundled = ROOT/'bin'/('windows-x64/allegrexrecomp.exe' if os.name == 'nt' else 'linux-x64/allegrexrecomp')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path, help='your own complete, supported ISO or CSO')
    parser.add_argument('--emitter', type=Path, default=bundled, help='patched allegrexrecomp (default: staged kit emitter)')
    args = parser.parse_args()
    try:
        result = measure(args.image, args.emitter)
    except (OSError, ValueError, RuntimeError, zlib.error) as exc:
        parser.exit(2, f'Measurement failed: {exc}\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
