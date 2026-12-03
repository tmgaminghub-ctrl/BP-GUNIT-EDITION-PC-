#!/usr/bin/env python3
"""Release acceptance on a *fresh extraction*. Only hand-written guest code.

python tests/smoke_hybrid_kit.py Bulletproof-Hybrid-PC-x64.zip
Linux needs a display (Xvfb + Mesa works). On Windows the extracted private
interpreter drives Tk, emits/compiles the module, and checks its machine code.
"""
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import time
import zipfile


def program(fixed):
    """Wrap the synthetic leaves in a tiny bootable PSP user-mode ELF. The
    module name and entry bias are inputs to the production attach guard. No
    retail image, guest instruction or module is read, and play.py's retail
    disc verification is never overridden. This test calls PPSSPP directly.
    """
    base = struct.unpack_from('<I', fixed, 24)[0]
    text = fixed[84:]  # the single LOAD from test_milestone_a.fixture()
    entry = base + 0x9e61c
    # The fixture's discovery prologue contains JALs to the scalar, merge and
    # lane-copy routines. Supply valid scratchpad addresses for their arguments.
    scalar, merge, lanes = struct.unpack_from('<I4xI4xI', text)
    one_pass = [0x3c040001, 0x34840041, 0x24850020, scalar, 0, merge, 0, lanes, 0]
    # Exactly 8 calls on v3 (4 on v2), then idle until the test closes the host.
    ops = one_pass*2 + [scalar, 0, scalar, 0, 0x1000ffff, 0]
    start = struct.pack(f'<{len(ops)}I', *ops)
    module = struct.pack('<HH28s5I', 0, 1, b'Engine', 0, 0, 0, 0, 0)
    names = b'\0.text\0.rodata.sceModuleInfo\0.start\0.shstrtab\0'
    off = 52 + 2*32
    meta = off + len(text); boot = meta + len(module); strings = boot + len(start)
    shoff = (strings + len(names) + 3) & ~3
    def section(name, typ, flags, va, pos, length, align=4):
        return struct.pack('<10I', names.index(name), typ, flags, va, pos, length, 0, 0, align, 0)
    header = struct.pack('<16sHHIIIIIHHHHHH', b'\x7fELF\x01\x01\x01', 2, 8, 1, entry, 52,
                         shoff, 0x10a23001, 52, 32, 2, 40, 5, 4)
    ph1 = struct.pack('<8I', 1, off, base, meta, len(text+module), len(text+module), 5, 4)
    ph2 = struct.pack('<8I', 1, boot, entry, entry, len(start), len(start), 5, 4)
    return ((header + ph1 + ph2 + text + module + start + names).ljust(shoff, b'\0') + bytes(40)
            + section(b'.text', 1, 6, base, off, len(text))
            + section(b'.rodata.sceModuleInfo', 1, 2, base+len(text), meta, len(module))
            + section(b'.start', 1, 6, entry, boot, len(start))
            + section(b'.shstrtab', 3, 0, 0, strings, len(names), 1))


def synthetic_sfo():
    keys = bytearray(); vals = bytearray(); entries = bytearray()
    for k, v in [('TITLE', 'Synthetic hybrid smoke test'), ('DISC_ID', 'ULUS10128'),
                 ('DISC_VERSION', '1.02'), ('CATEGORY', 'UG'), ('PSP_SYSTEM_VER', '6.60')]:
        value = v.encode() + b'\0'; size = (len(value)+3) & ~3
        entries += struct.pack('<HHIII', len(keys), 0x0204, len(value), size, len(vals))
        keys += k.encode() + b'\0'; vals += value.ljust(size, b'\0')
    keys.extend(bytes(-len(keys) % 4)); offset = 20 + len(entries)
    return struct.pack('<4s4I', b'\0PSF', 0x101, offset, offset+len(keys), len(entries)//16) + entries + keys + vals


def close_window(process):
    if os.name != 'nt':
        process.terminate()  # SDL translates SIGTERM to SDL_QUIT
        return
    import ctypes
    from ctypes import wintypes
    api = ctypes.windll.user32
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    @callback
    def close(hwnd, unused):
        pid = wintypes.DWORD(); name = ctypes.create_unicode_buffer(128)
        api.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
        api.GetClassNameW(wintypes.HWND(hwnd), name, len(name))
        if pid.value == process.pid and name.value == 'PPSSPPWnd':
            api.PostMessageW(wintypes.HWND(hwnd), 0x10, 0, 0)  # WM_CLOSE
        return True
    api.EnumWindows(close, 0)


def run_host(play, d, disc, plugin, extended):
    kit = play.ROOT; runtime = kit/'runtime'; log = d/'bridge.txt'; detail = d/'player.txt'
    exe = runtime/('PPSSPPWindows64.exe' if play.WIN else 'PPSSPPSDL')
    env = dict(os.environ, BP_AOT_PATH=str(plugin), BP_AOT_AUDIT='1', BP_AOT_LOG=str(log),
               XDG_CONFIG_HOME=str(d/'config'), SDL_AUDIODRIVER='dummy', LIBGL_ALWAYS_SOFTWARE='1')
    if play.WIN:
        stick = d/'memstick'; stick.mkdir(); (runtime/'installed.txt').write_text(str(stick)+'\n', encoding='utf-8')
    flags = ['--windowed', '-J', '--graphics='+('directx11' if play.WIN else 'gles'), '--log='+str(detail)]
    goal = 8 if extended else 4
    with (d/'stderr.txt').open('wb') as stderr:
        proc = subprocess.Popen([exe, *flags, disc], cwd=runtime, env=env, stdout=stderr, stderr=subprocess.STDOUT)
        try:
            end = time.monotonic() + 65
            while proc.poll() is None and time.monotonic() < end:
                if log.exists() and f' calls={goal} ' in log.read_text():
                    close_window(proc); break
                time.sleep(0.2)
            else:
                raise RuntimeError(f'Player did not reach {goal} synthetic native calls (status {proc.poll()}).')
            if proc.wait(timeout=20) != 0:
                raise RuntimeError(f'Player exited with {proc.returncode}')
            rows = log.read_text().splitlines()
            print('\n'.join(rows), flush=True)
            counts = dict(re.findall(r'(\w+)=(\d+)', rows[-1]))
            n = 3 if extended else 1
            assert rows[0].startswith('attach ') and f' exact={n} ' in rows[0] and 'audit_first=1' in rows[0]
            assert rows[-1].startswith('stop ') and tuple(int(counts[k]) for k in (
                'calls','distinct','audited','mismatches','invalid_accesses')) == (goal,n,n,0,0)
            if extended:
                c = play.milestone_counters(rows)
                assert (c['promoted_calls'], c['promoted_audited'], c['vfpu_calls']) == (4,2,2)
        except BaseException:
            for f in (log, detail, d/'stderr.txt'):
                if f.is_file(): print(f.name, f.read_text(errors='replace')[-4500:], flush=True)
            raise
        finally:
            if proc.poll() is None: proc.kill(); proc.wait()


def exercise(tmp):
    # Running the script from the extracted kit with the end user's interpreter.
    root = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(root)); sys.path.insert(0, str(root/'tests'))
    import play
    import check_local_native as oracle
    import tkinter as tk
    import campaign
    assert not play.cs.player_issue(root, 'hybrid')
    window = tk.Tk(); window.withdraw(); app = campaign.App(window); window.update_idletasks()
    if play.WIN:
        for key in ('tcl_library','tk_library'):
            assert Path(str(window.tk.getvar(key))).resolve().is_relative_to(root/'vendor/python-win64')
    assert app.photo and app.mode.get() == 'hybrid' and not app.play_status.cget('text')
    app.close()
    fixed = (tmp/'fixture.elf').read_bytes()
    disc = tmp/'synthetic'; game = disc/'PSP_GAME'; (game/'SYSDIR').mkdir(parents=True)
    (game/'SYSDIR/EBOOT.BIN').write_bytes(program(fixed)); (game/'PARAM.SFO').write_bytes(synthetic_sfo())
    for extended in (False, True):
        d = tmp/('v3' if extended else 'v2'); d.mkdir(); plugin = d/play.PLUGIN
        counts = play.build_fixed_module(fixed, d, d, milestone_a=extended)
        assert counts['leaves'] == (3 if extended else 1) and counts['spans'] == 0
        assert oracle.check(plugin) == ((3,14,21) if extended else (1,3,3))
        run_host(play, d, disc, plugin, extended)


def smoke(archive):
    from test_milestone_a import fixture
    with tempfile.TemporaryDirectory(prefix='Hybrid kit test ') as tmp:
        tmp = Path(tmp).resolve(); (tmp/'fixture.elf').write_bytes(fixture()[0])
        with zipfile.ZipFile(archive) as z:
            for member in z.infolist():
                path = Path(z.extract(member, tmp))
                if os.name != 'nt' and member.external_attr >> 16 & 0o111:
                    path.chmod(path.stat().st_mode | 0o111)
        root = tmp/'Bulletproof PC'
        env = {k:v for k,v in os.environ.items() if not k.startswith(('PYTHON','TCL_','TK_','BP_AOT_'))}
        python = sys.executable
        if os.name == 'nt':
            python = root/'vendor/python-win64/python.exe'; env['PATH'] = str(Path(os.environ['SystemRoot'])/'System32')
        def run(cmd, **kw): subprocess.run(cmd, check=True, env=env, cwd=root, timeout=240, **kw)
        run([python,'-B','tools/verify_files.py'])
        if os.name != 'nt':
            libs = subprocess.check_output(['ldd', root/'runtime/PPSSPPSDL'], text=True)
            missing = [line.strip() for line in libs.splitlines() if 'not found' in line]
            if missing: raise RuntimeError('Missing player libraries: ' + ', '.join(missing))
        run([root/'Play Bulletproof.exe','--help'] if os.name == 'nt' else [root/'Play on Linux.sh','--help'], stdout=subprocess.DEVNULL)
        run([python,'-B','tests/smoke_hybrid_kit.py','--exercise',tmp])
        print('Full hybrid kit verified on', sys.platform, flush=True)


if __name__ == '__main__':
    if sys.argv[1] == '--exercise': exercise(Path(sys.argv[2]))
    else: smoke(Path(sys.argv[1]))
