"""Run the local, text-only recompiler on a fixed ELF in a caller-owned scratch directory."""
import os
import subprocess


def emit_engine(tool, fixed, directory, *, log=None):
    elf = directory / 'Engine.elf'
    elf.write_bytes(fixed)
    result = subprocess.run([str(tool), 'emit', str(elf), str(directory), 'bulletproof'],
                            env=dict(os.environ, PSPRECOMP_TEXT_ONLY='1'),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if log is not None:
        log.write_bytes(result.stdout)
    if result.returncode:
        raise RuntimeError(f'Recompiler failed ({result.returncode})' + (f': {log}' if log else ''))
    return ((directory / 'bulletproof_funcs.c').read_text(),
            (directory / 'bulletproof_funcs.h').read_text())
