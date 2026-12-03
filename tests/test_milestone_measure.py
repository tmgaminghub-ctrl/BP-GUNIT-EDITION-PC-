#!/usr/bin/env python3
"""Regression checks for static-vs-live milestone evidence. Synthetic inputs only."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from test_disc import csov1, tinyiso
from test_milestone_a import ROOT, SCALAR, MERGE, MOVES, CONTROL, HEADER, fixture
import play
import measure_milestone_a as measurement
from emitter import emit_engine


class TestMeasurement(unittest.TestCase):
    def compare_overlap(self, fixed, source, header):
        text_words = (len(fixed) - 84) // 4
        report = measurement.compare(source, header, fixed, text_words)
        self.assertEqual(report['scalar']['selected_positions'], 7)
        self.assertEqual(report['milestone_a']['selected_positions'], 18)
        self.assertEqual(report['milestone_a']['vfpu_move_positions'], 5)
        self.assertEqual(report['delta'], dict(whole_routines=2, positions_gained=11, positions_lost=0,
                                              net_positions=11, span_to_whole_positions=4))

    def test_span_promotion_not_counted_as_new_positions(self):
        fixed, source = fixture([SCALAR, [SCALAR[0]]*4 + MERGE, MOVES, CONTROL])
        self.compare_overlap(fixed, source, HEADER)

    @unittest.skipUnless(os.environ.get('BP_TEST_EMITTER'), 'optional: set BP_TEST_EMITTER to patched emitter')
    def test_one_real_emission_for_both_profiles(self):
        fixed, _ = fixture([SCALAR, [SCALAR[0]]*4 + MERGE, MOVES, CONTROL])
        with tempfile.TemporaryDirectory() as tmp:
            source, header = emit_engine(Path(os.environ['BP_TEST_EMITTER']), fixed, Path(tmp))
            self.compare_overlap(fixed, source, header)

    def test_empty_selection_and_text_bounds(self):
        for routine, leaves in ((CONTROL, 0), (SCALAR, 1)):
            fixed, source = fixture([routine])
            result = measurement.compare(source, HEADER, fixed, (len(fixed)-84)//4)
            self.assertEqual(result['milestone_a']['leaves'], leaves)
            self.assertEqual(result['scalar'], result['milestone_a'])
            self.assertFalse(any(result['delta'].values()))
        fixed, source = fixture()
        with self.assertRaisesRegex(ValueError, 'out-of-text'):
            measurement.compare(source, HEADER, fixed, 2)

    def test_disc_gate_no_output_or_emission_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp)/'not-the-title.iso'; raw, _ = tinyiso(); image.write_bytes(raw)
            cmd = [sys.executable, '-B', ROOT/'tools/measure_milestone_a.py', image, '--emitter', sys.executable]
            run = subprocess.run(cmd, capture_output=True, text=True)
            self.assertNotEqual(run.returncode, 0); self.assertEqual(run.stdout, '')
            self.assertIn('Missing disc file', run.stderr)
            # Even a matching identity/boot is insufficient if the full-image hash fails.
            with mock.patch.object(measurement.cs, 'read_title', return_value=(b'boot', {}, {'format':'test'})), \
                 mock.patch.object(measurement.cs, 'TOTAL', len(raw)), \
                 mock.patch.object(measurement, 'emit_engine') as emit, contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaisesRegex(ValueError, 'Full-disc verification failed'):
                    measurement.measure(image, Path(sys.executable))
                emit.assert_not_called()
            self.assertEqual(image.read_bytes(), raw)

    def test_same_logical_image_and_retained_boot_on_iso_and_cso(self):
        raw, payload = tinyiso()
        digest = hashlib.sha256(raw).hexdigest()
        # Substitute only the synthetic revision's title-reader and expected constants.
        # The sector reader, full hash, change detection and receipt are production code.
        def read_fixture(path):
            with path.open('rb') as f:
                disc = measurement.cs.Disc(f)
                return disc.file('TEST.BIN', 3000), {}, {'format': disc.kind}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(measurement.cs, 'read_title', read_fixture), \
             mock.patch.object(measurement.cs, 'TOTAL', len(raw)), mock.patch.object(measurement.cs, 'LOGICAL_HASH', digest):
            for ext, contents in (('iso', raw), ('cso', csov1(raw))):
                image = Path(tmp)/('synthetic.'+ext); image.write_bytes(contents)
                boot, receipt = measurement.cs.verified_boot(image)
                self.assertEqual((boot, receipt['sha256'], receipt['logical_bytes']), (payload, digest, len(raw)))
                self.assertTrue(measurement.cs.cached_ok(receipt))
                self.assertEqual(receipt['stamp']['bytes'], len(contents))
            def touch_during_verification(*_):
                stat = image.stat(); os.utime(image, ns=(stat.st_atime_ns, stat.st_mtime_ns+2_000_000_000))
            with self.assertRaisesRegex(ValueError, 'changed'):
                measurement.cs.verified_boot(image, touch_during_verification)

    def test_report_is_aggregates_only_and_cleans_scratch(self):
        fixed, source = fixture(); scratch = []
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp)/'private-disc'; image.touch()
            def emit(tool, elf, path):
                self.assertEqual(elf, fixed); scratch.append(path)
                (path/'local-only').write_bytes(elf)
                return source, HEADER
            # Test the writer/driver, not the identity of a commercial image.
            with mock.patch.object(measurement.cs, 'verified_boot', return_value=(b'boot', {'sha256':'verified', 'path':str(image)})), \
                 mock.patch.object(measurement, 'prepare', return_value=(fixed,)), \
                 mock.patch.object(measurement, 'emit_engine', side_effect=emit) as runner, \
                 contextlib.redirect_stderr(io.StringIO()):
                report = measurement.measure(image, Path(sys.executable))
            runner.assert_called_once(); self.assertFalse(scratch[0].exists())
            self.assertIsNone(report['live_audit']); self.assertEqual(report['logical_disc_sha256'], 'verified')
            with Path(sys.executable).open('rb') as f:
                self.assertEqual(report['emitter_sha256'], hashlib.file_digest(f, 'sha256').hexdigest())
            text = json.dumps(report)
            for private in (str(image), str(scratch[0]), '0x0880', 'psp_body_', 'psp_mfv('):
                self.assertNotIn(private, text)


class TestAuditEvidence(unittest.TestCase):
    attach = 'attach disc=ULUS10128 revision=1.02 profile=milestone-a audit_first=1 exact=3 promoted_whole=2'
    stop = ('stop calls=6 distinct=3 audited=3 mismatches=0 invalid_accesses=0 '
            'promoted_calls=4 promoted_distinct=2 promoted_audited=2 vfpu_calls=2')

    def test_clean_merge_only_and_reattach(self):
        rows = [self.attach, 'sample calls=1', self.attach.replace('attach ', 'reattach '), self.stop.replace('vfpu_calls=2', 'vfpu_calls=0')]
        c = play.milestone_counters(rows)
        self.assertEqual((c['promoted_calls'], c['promoted_audited'], c['vfpu_calls']), (4,2,0))

    def test_legacy_incomplete_unexercised_and_failed_are_not_evidence(self):
        no_hits = self.stop.replace('promoted_calls=4','promoted_calls=0').replace('promoted_distinct=2','promoted_distinct=0').replace('promoted_audited=2','promoted_audited=0').replace('vfpu_calls=2','vfpu_calls=0')
        for rows in ([], [self.attach], [self.attach, self.stop.replace('stop ', 'sample ')],
                     [self.attach, self.stop, self.attach, self.stop],
                     [self.attach.replace('milestone-a','scalar'), self.stop],
                     [self.attach.replace('1.02','1.01'), self.stop],
                     [self.attach.replace('audit_first=1','audit_first=0'), self.stop],
                     [self.attach.replace('promoted_whole=2','promoted_whole=0'), self.stop],
                     [self.attach, no_hits], [self.attach, 'quarantined leaf offset=fixture', self.stop],
                     [self.attach, 'ERROR: local native module did not link', self.stop],
                     [self.attach.replace('promoted_whole=2','promoted_whole=1'), self.stop],
                     [self.attach, self.stop.replace('promoted_audited=2','promoted_audited=1')],
                     [self.attach, self.stop.replace('mismatches=0','mismatches=1')],
                     [self.attach, self.stop.replace('invalid_accesses=0','invalid_accesses=1')],
                     [self.attach, self.stop.replace('invalid_accesses=0','')]):
            with self.subTest(rows=rows), self.assertRaises(RuntimeError):
                play.milestone_counters(rows)


if __name__ == '__main__':
    unittest.main(verbosity=2)
