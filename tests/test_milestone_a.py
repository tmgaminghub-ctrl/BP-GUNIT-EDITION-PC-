#!/usr/bin/env python3
"""Milestone A, without any title data. Set BP_TEST_EMITTER to also run the real emitter."""
import contextlib
import io
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import play
from leaves import BASE, BODY, MILESTONE_ALLOWED, admissible, emit_local, span_groups
from emitter import emit_engine

REGS = 'zero at v0 v1 a0 a1 a2 a3 t0 t1 t2 t3 t4 t5 t6 t7 s0 s1 s2 s3 s4 s5 s6 s7 t8 t9 k0 k1 gp sp fp ra'.split()
HEADER = '#define PSPRECOMP_SCALAR_VFPU_MOVES 1\n' + ''.join(
    f'#define r_{reg} psp_cpu.r[{i}]\n' for i, reg in enumerate(REGS))
JR = (0x03e00008, 'jr $ra', '')
NOP = (0, 'nop', ';')
# Hand-written examples; each tuple has a word and the expected emitter form.
SCALAR = [(0x2482000b, 'addiu $v0, $a0, 11', 'r_v0 = r_a0 + 11;'), JR, NOP]
MERGE = [(0x88820003, 'lwl $v0, 3($a0)', 'r_v0 = psp_lwl(r_v0, r_a0 + 3);'),
         (0x98860000, 'lwr $a2, 0($a0)', 'r_a2 = psp_lwr(r_a2, r_a0 + 0);'),
         (0xa8a20003, 'swl $v0, 3($a1)', 'psp_swl(r_v0, r_a1 + 3);'), JR,
         (0xb8a6fffc, 'swr $a2, -4($a1)', 'psp_swr(r_a2, r_a1 + -4);')]
MOVES = [(0x48650063, 'mfv $a1, v99', 'r_a1 = psp_mfv(99);'),
         (0x48e5007f, 'mtv $a1, v127', 'psp_mtv(127, r_a1);'),
         (0x4860007f, 'mfv $zero, v127', ';'),
         (0x48e00023, 'mtv $zero, v35', 'psp_mtv(35, r_zero);'), JR,
         (0x4862007f, 'mfv $v0, v127', 'r_v0 = psp_mfv(127);')]
CONTROL = [(0x48e40080, 'mtvc $a0, v0', 'psp_unimplemented(0, "mtvc");'), JR, NOP]


def body(addr, routine):
    lines = [f'static void psp_body_{addr:08X}(uint32_t _entry) {{', '    PSP_SP_ENTER();']
    for i, (_, asm, statement) in enumerate(routine):
        lines.append(f'    /* {addr + i*4:08X}  {asm} */')
        if statement:
            lines.append('    ' + statement)
    return '\n'.join([*lines, '    return;', '}\n'])


def fixture(routines=None):
    if routines is None:
        routines = [SCALAR, MERGE, MOVES, CONTROL]
    # The entry's JALs seed discovery. Only individual leaves run in the test.
    prefix, code, functions = [], [], []
    for routine in routines:
        addr = BASE + 4*(2*len(routines) + 2 + len(code))
        prefix.extend([0x0c000000 | ((addr >> 2) & 0x03ffffff), 0])
        code.extend(w for w, _, _ in routine)
        functions.append(body(addr, routine))
    words = prefix + [JR[0], 0] + code
    text = struct.pack(f'<{len(words)}I', *words)
    elf = struct.pack('<16sHHIIIIIHHHHHH', b'\x7fELF\x01\x01\x01', 2, 8, 1, BASE,
                      52, 0, 0, 52, 32, 1, 40, 0, 0)
    ph = struct.pack('<8I', 1, 84, BASE, BASE, len(text), len(text), 5, 4)
    return elf + ph + text, '\n'.join(functions)


CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')


class TestMilestoneA(unittest.TestCase):
    def test_opt_in_uses_separate_cache_and_audits(self):
        # Exercise launch configuration, NOT a boot test. No disc or player needed.
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            kit = Path(tmp).resolve(); data = kit/'data'; runtime = kit/'runtime'; runtime.mkdir()
            exe = runtime/('PPSSPPWindows64.exe' if play.WIN else 'PPSSPPSDL'); exe.touch()
            image = kit/'synthetic'; plugin = kit/'synthetic-module'
            cfg = play.cs.read_config(data); cfg['mode'] = 'compat'; play.cs.save_config(data, cfg)
            stack.enter_context(mock.patch.object(play, 'ROOT', kit))
            stack.enter_context(mock.patch.object(play.platform, 'machine', return_value='x86_64'))
            if not play.WIN: stack.enter_context(mock.patch.object(sys, 'platform', 'linux'))
            stack.enter_context(mock.patch.object(play, 'read_title', return_value=(b'', None,
                dict(title='Fixture', disc_id='test', revision='test'))))
            build = stack.enter_context(mock.patch.object(play, 'ensure_native', return_value=plugin))
            def fake_run(cmd, env, cwd):
                self.assertEqual((cmd[0], cmd[-1], cwd), (str(exe), str(image), runtime))
                self.assertEqual((env['BP_AOT_AUDIT'], env['BP_AOT_PATH']), ('1', str(plugin)))
                Path(env['BP_AOT_LOG']).write_text(
                    'attach disc=ULUS10128 revision=1.02 exact=1 promoted_whole=1 profile=milestone-a audit_first=1\n'
                    'stop calls=1 distinct=1 audited=1 vfpu_calls=0 promoted_calls=1 promoted_distinct=1 '
                    'promoted_audited=1 mismatches=0 invalid_accesses=0\n')
                return subprocess.CompletedProcess(cmd, 0)
            run = stack.enter_context(mock.patch.object(play.subprocess, 'run', side_effect=fake_run))
            args = ['play.py', str(image), '--data', str(data), '--milestone-a']
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            with mock.patch.object(sys, 'argv', args+['--build-only']):
                self.assertEqual(play.main(), 0); run.assert_not_called()
                build.assert_called_once_with(b'', data/'native'/play.ARCH/'milestone-a', False, milestone_a=True)
            with mock.patch.object(sys, 'argv', args), self.assertRaisesRegex(ValueError, '--verify-full'):
                play.main()
            run.assert_not_called()
            image.touch(); rec = dict(path=str(image), stamp=play.cs.stamp(image), sha256=play.cs.LOGICAL_HASH)
            with mock.patch.object(sys, 'argv', args+['--verify-full']), mock.patch.object(play, 'verify_disc', return_value=rec):
                self.assertEqual(play.main(), 0); run.assert_called_once()
            self.assertEqual(play.cs.read_config(data)['mode'], 'compat')

    def test_refuses_unsafe_leaves(self):
        for op in ('mfvc', 'mtvc', 'vpfxs', 'vadd', 'lv.q', 'syscall', 'jal'):
            sample = [(0, op, ';'), JR, NOP]
            with self.subTest(op=op):
                self.assertFalse(admissible(BASE, BODY.match(body(BASE, sample))[2], MILESTONE_ALLOWED))
        for insn in [(0x48640002, 'mfv $a0, v2', 'psp_unimplemented(0, "mfv");'),
                     (0x487f0002, 'mfv $ra, v2', 'r_ra = psp_mfv(2);')]:
            sample = BODY.match(body(BASE, [JR, insn]))[2]
            self.assertFalse(admissible(BASE, sample, MILESTONE_ALLOWED))

    def test_spans_stop_at_extended_operations(self):
        for insn in (MOVES[0], MERGE[0], CONTROL[0]):
            routine = [SCALAR[0]]*4 + [insn] + [SCALAR[0]]*4 + [JR, NOP]
            spans = span_groups(body(BASE, routine), set(), {BASE})
            self.assertEqual([(a, len(lines)) for a, lines in spans], [(BASE, 4), (BASE+20, 4)])

    def test_rejects_wrong_encoding_or_operand_in_delay_slot(self):
        fixed, source = fixture()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/'local.c'
            for mask in (0x80, 0x100, 1, 1 << 16, 1 << 21):
                bad = fixed.replace(struct.pack('<I', MOVES[-1][0]), struct.pack('<I', MOVES[-1][0] ^ mask))
                with self.subTest(mask=mask), self.assertRaisesRegex(ValueError, 'disagrees'):
                    emit_local(source, HEADER, bad, out, milestone_a=True)
            with self.assertRaisesRegex(ValueError, 'updated emitter'):
                emit_local(source, HEADER.split('\n', 1)[1], fixed, out, milestone_a=True)

    def verify_module(self, d, fixed, source, header, extended):
        out = d/'local.c'
        counts = emit_local(source, header, fixed, out, milestone_a=extended)
        self.assertEqual(counts, dict(leaves=3 if extended else 1, spans=0,
            guest_instructions_in_leaves=14 if extended else 3, guest_instructions_in_spans=0,
            promoted_whole=2 if extended else 0, vfpu_whole=int(extended), vfpu_move_positions=5 if extended else 0))
        plugin = d/('sample.dll' if os.name == 'nt' else 'sample.so')
        units = play.split_for_cc(out) if extended else [out]
        flags = ['-shared'] if os.name == 'nt' else ['-shared', '-fPIC']
        subprocess.run([CC, *flags, '-I'+str(ROOT/'bridge'), '-I'+str(ROOT/'toolkit/include'),
                        *units, '-o', plugin], check=True)
        output = subprocess.check_output([sys.executable, '-B', ROOT/'tests/check_local_native.py', plugin], text=True)
        self.assertIn('21 register/VFPU/memory comparisons' if extended else '3 register/memory comparisons', output)
        return plugin

    @unittest.skipUnless(CC, 'needs a C compiler to exercise the locally generated module')
    def test_compile_and_differential(self):
        fixed, source = fixture()
        with tempfile.TemporaryDirectory() as tmp:
            for extended in (False, True):
                with self.subTest(extended=extended):
                    self.verify_module(Path(tmp), fixed, source, HEADER, extended)

    @unittest.skipUnless(CC and os.environ.get('BP_TEST_EMITTER'), 'optional: set BP_TEST_EMITTER to the patched allegrexrecomp')
    def test_pinned_emitter_to_native(self):
        fixed, _ = fixture()
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            source, header = emit_engine(Path(os.environ['BP_TEST_EMITTER']), fixed, d)
            for extended in (False, True):
                self.verify_module(d, fixed, source, header, extended)

    @unittest.skipUnless(sys.platform.startswith('linux') and CC and shutil.which('c++') and
                         os.environ.get('BP_TEST_EMITTER') and os.environ.get('BP_TEST_PPSSPP'),
                         'optional Linux bridge test: set BP_TEST_EMITTER and BP_TEST_PPSSPP (1.20.4 source)')
    def test_bridge_against_ppsspp_handlers(self):
        pp = Path(os.environ['BP_TEST_PPSSPP']).resolve()
        fixed, _ = fixture()
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            source, header = emit_engine(Path(os.environ['BP_TEST_EMITTER']), fixed, d)
            plugin = self.verify_module(d, fixed, source, header, True)
            harness = d/'bridge-audit'
            subprocess.run(['c++', '-std=c++17', '-O1', '-DNDEBUG', '-ffunction-sections', '-fdata-sections',
                            '-I'+str(ROOT/'bridge'), '-I'+str(pp), '-I'+str(pp/'ext'), ROOT/'tests/bridge_audit.cpp',
                            pp/'Core/MIPS/MIPSInt.cpp', pp/'Core/MIPS/MIPSIntVFPU.cpp', '-Wl,--gc-sections', '-ldl',
                            '-o', harness], check=True)
            text = d/'synthetic.text'; text.write_bytes(fixed[84:])
            for seed, mode in [(n, 'clean') for n in range(4)] + [(1, 'unmatched'), (2, 'lane-fault')]:
                log = d/f'synthetic-{mode}-{seed}.txt'
                env = dict(os.environ, BP_AOT_AUDIT='1', BP_AOT_PATH=str(plugin), BP_AOT_LOG=str(log))
                with self.subTest(seed=seed, mode=mode):
                    subprocess.run([harness, text, str(seed), mode], env=env, check=True)
                    rows = log.read_text().splitlines()
                    if mode == 'lane-fault':
                        self.assertTrue(any(row.startswith('quarantined ') for row in rows))
                        self.assertIn('audited=2 mismatches=2 invalid_accesses=0', rows[-1])
                        with self.assertRaisesRegex(RuntimeError, 'discrepancy'):
                            play.milestone_counters(rows)
                    else:
                        c = play.milestone_counters(rows)
                        self.assertEqual((c['calls'], c['audited'], c['promoted_calls'], c['promoted_audited'], c['vfpu_calls']),
                                         (6,3,4,2,2) if mode == 'clean' else (4,2,2,1,0))
                        self.assertIn('promoted_whole=' + ('2' if mode == 'clean' else '1'), rows[0])


if __name__ == '__main__':
    unittest.main(verbosity=2)
