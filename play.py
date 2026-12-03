#!/usr/bin/env python3
"""Build local Engine AOT code and play ULUS10128 v1.02. Your CSO/ISO is opened read-only.
Run without arguments (or from the campaign launcher) to use the remembered disc."""
import argparse,hashlib,json,os,platform,re,shutil,subprocess,sys,tempfile,time,zlib
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'tools'));sys.path.insert(0,str(ROOT/'launcher'))
from disc import read_title
from prx import prepare, BOOT_HASH, ENGINE_TEXT_WORDS
from leaves import emit_local
from emitter import emit_engine
import campaign_store as cs
WIN=os.name=='nt'
ARCH='windows-x64' if WIN else 'linux-x64'
PLUGIN='engine-leaves.dll' if WIN else 'engine-leaves.so'
DEFAULT_INI='''[General]
FirstRun = False
CheckForNewVersion = False
EnableDiscordPresence = False
[CPU]
CPUCore = 3
[Graphics]
GraphicsBackend = 0 (OPENGL)
InternalResolution = 2
VSyncInterval = 1
[Control]
ShowTouchControls = False
[Network]
EnableWlan = False
'''

def set_hybrid_cpu(ini):
    # Keep the normal settings/saves path. The upstream -J CLI option prevents
    # future preference changes from being saved, which is wrong for a game kit.
    s=ini.read_text(encoding='utf-8-sig'); lines=s.splitlines(keepends=True); idx=next((i for i,x in enumerate(lines) if x.strip().casefold()=='[cpu]'),None)
    if idx is None:s=s.rstrip()+'\n[CPU]\nCPUCore = 3\n'
    else:
        end=next((i for i in range(idx+1,len(lines)) if lines[i].lstrip().startswith('[')),len(lines))
        at=next((i for i in range(idx+1,end) if re.match(r'^\s*CPUCore\s*=',lines[i],re.I)),None)
        if at is not None and lines[at].split('=',1)[1].strip()=='3':return
        if at is None:lines.insert(idx+1,'CPUCore = 3\n')
        else:lines[at]='CPUCore = 3\n'
        s=''.join(lines)
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=ini.parent,delete=False) as f:f.write(s);name=f.name
    os.replace(name,ini)

def prepare_display(ini,cfg,args):
    """Resolve the launcher's display choice plus per-run overrides, then write it
    into this kit's private ppsspp.ini. Returns the effective display dict."""
    display=dict(cfg['display'])
    if getattr(args,'display_mode',None):display['mode']=args.display_mode
    if getattr(args,'fullscreen',False):display['mode']='fullscreen'
    if getattr(args,'windowed',False):display['mode']='windowed'
    if getattr(args,'width',None):display['width']=args.width
    if getattr(args,'height',None):display['height']=args.height
    if getattr(args,'render',None):display['render']=args.render
    if getattr(args,'vsync',None) is not None:display['vsync']=args.vsync
    display=cs.normalize_display(display)
    cs.apply_display(ini,display)
    return display


def sha(p):
    with Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def pick():
    try:
        import tkinter as tk
        from tkinter import filedialog
        root=tk.Tk();root.withdraw(); result=filedialog.askopenfilename(title='Select your Bulletproof USA v1.02 disc',filetypes=[('PSP disc images','*.iso *.cso *.ISO *.CSO'),('All files','*')]);root.destroy();return result
    except Exception:
        if shutil.which('zenity'):
            p=subprocess.run(['zenity','--file-selection','--title=Select your Bulletproof USA v1.02 disc'],capture_output=True,text=True);return p.stdout.rstrip('\n') if not p.returncode else ''
        raise ValueError('Supply the path to your own USA v1.02 ISO/CSO on the command line.')

def split_for_cc(path):
    # TinyCC can handle a single TU instantly; split it for conventional compilers.
    s=path.read_text(); a=s.index('static void psp_body_'); b=s.index('static const BP_Leaf leaves[]='); pre=s[:a]
    pre=pre.replace('static const BP_Host *host;', 'const BP_Host *host;').replace('static uint32_t *bp_regs;', 'uint32_t *bp_regs;')
    extern=pre.replace('const BP_Host *host;', 'extern const BP_Host *host;').replace('uint32_t *bp_regs;', 'extern uint32_t *bp_regs;')
    decl=[]; units=[];start=a
    for m in re.finditer(r'^static const uint32_t code_(\d+)\[\]=\{[^\n]+;\n',s[a:b],re.M):
        i=int(m[1]);end=a+m.end();decl.append(f'extern int wrap_{i}(void); extern const uint32_t code_{i}[];')
        if end-start>=102400 or end==b:
            body=s[start:end].replace('static int wrap_', 'int wrap_').replace('static const uint32_t code_', 'const uint32_t code_'); f=path.with_name('unit'+str(len(units))+'.c');f.write_text(extern+body);units.append(f);start=end
    if start!=b or not units:raise ValueError('Cannot partition generated code')
    tail=path.with_name('dispatch.c');tail.write_text(pre+'\n'.join(decl)+'\n'+s[b:]);return [*units,tail]

def build_fixed_module(fixed, d, logs, *, milestone_a=False):
    """Emit and compile an already relocated ELF. Used after the disc gate, or
    directly by the synthetic release check in its temporary directory."""
    tool = ROOT/'bin'/ARCH/('allegrexrecomp.exe' if WIN else 'allegrexrecomp')
    packaged = ROOT/'vendor'/('tinycc-win64/tcc.exe' if WIN else 'tinycc-linux-x64/tcc')
    if WIN:
        cc = str(packaged)
    else:
        tcc = str(packaged) if packaged.is_file() else shutil.which('tcc')
        cc = (tcc if shutil.which('ld') else None) or shutil.which('cc')
    if not cc: raise ValueError('Install GNU binutils and libc development headers or a C compiler, then retry.')
    if not WIN:
        for exe in (tool, packaged):
            if exe.is_file() and not os.access(exe, os.X_OK): exe.chmod(exe.stat().st_mode | 0o100)
    print('Generating C with allegrexrecomp...',flush=True)
    emitted,header=emit_engine(tool,fixed,d,log=logs/'emitter.txt')
    source=d/'local.c'; counts=emit_local(emitted,header,fixed,source,milestone_a=milestone_a)
    del emitted,header
    print(f"Compiling {counts['leaves']} whole routines and {counts['spans']} additional straight-line code sequences...",flush=True)
    flags=['-shared'] if WIN else ['-shared','-fPIC','-O0','-fvisibility=hidden'] if Path(cc).name!='tcc' else ['-shared','-fPIC']
    # TinyCC's -shared emits a normal PE DLL; it also honors __declspec(dllexport).
    units=[source] if WIN or Path(cc).name=='tcc' else split_for_cc(source)
    inc=['-I'+str(ROOT/'bridge'),'-I'+str(ROOT/'toolkit/include')]
    if not WIN and Path(cc).name=='tcc':
        # Link the freestanding object with a non-executable stack. Some TinyCC
        # versions omit the modern ELF stack note on shared-library output.
        tcc_flags = ['-B'+str(packaged.parent)] if cc == str(packaged) else []
        commands=[[cc,*tcc_flags,'-c','-fPIC',*inc,str(source),'-o',str(d/'local.o')],
                  [shutil.which('ld'),'-shared','-z','noexecstack','-z','relro','-z','now','-o',str(d/PLUGIN),str(d/'local.o')]]
    else:commands=[[cc,*flags,*inc,*map(str,units),'-o',str(d/PLUGIN)]]
    with (logs/'compile.txt').open('wb') as log:
        for cmd in commands:
            proc=subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT)
            if proc.returncode:break
    if proc.returncode or not (d/PLUGIN).exists():raise RuntimeError('Native compilation failed: '+str(logs/'compile.txt')+'\n'+(logs/'compile.txt').read_text(errors='replace')[-1200:])
    return counts

def ensure_native(boot,cache,rebuild,*,milestone_a=False):
    tool=ROOT/'bin'/ARCH/('allegrexrecomp.exe' if WIN else 'allegrexrecomp'); plugin=cache/PLUGIN; meta=cache/'build.json'; cache.mkdir(parents=True,exist_ok=True)
    if not tool.is_file():raise ValueError('Recompiler missing. Extract the entire kit.')
    profile = 'milestone-a' if milestone_a else 'scalar'
    sig=hashlib.sha256('/'.join((profile,BOOT_HASH,ARCH,sha(tool),sha(ROOT/'tools/emitter.py'),sha(ROOT/'tools/leaves.py'),
                                sha(ROOT/'bridge/bp_abi.h'),sha(ROOT/'toolkit/include/psprecomp/recomp_rt.h'))).encode()).hexdigest()
    if not rebuild and plugin.is_file() and meta.is_file():
        try:m=json.loads(meta.read_text());valid=m['signature']==sig and m['binary_sha256']==sha(plugin)
        except (KeyError,ValueError):valid=False
        if valid:
            print(f"Using verified local module: {m['leaves']} complete routines + {m['spans']} AOT instruction sequences.",flush=True);return plugin
    with tempfile.TemporaryDirectory(prefix='build-',dir=cache) as t:
        d=Path(t); fixed,*_=prepare(boot)
        counts=build_fixed_module(fixed,d,cache,milestone_a=milestone_a)
        if milestone_a:
            positions = counts['guest_instructions_in_leaves'] + counts['guest_instructions_in_spans']
            print(f"Milestone A static selection: {counts['promoted_whole']} additional whole routines; "
                  f"{counts['vfpu_whole']} contain {counts['vfpu_move_positions']} VFPU data moves. "
                  f"{positions:,} / {ENGINE_TEXT_WORDS:,} engine positions selected (not runtime coverage).",flush=True)
        m={'signature':sig,'profile':profile,'boot_sha256':BOOT_HASH,**counts,'binary_sha256':sha(d/PLUGIN),'target':ARCH}
        os.replace(d/PLUGIN,plugin);(d/'receipt.json').write_text(json.dumps(m,indent=2)+'\n');os.replace(d/'receipt.json',meta)
    return plugin

def milestone_counters(rows):
    """Acceptance evidence is one audited boot, optionally with state reattaches.
    Never upgrade a sample, legacy log, or an unreached promotion to a pass."""
    def fields(line):
        return dict(item.split('=', 1) for item in line.split()[1:] if '=' in item)

    attaches = [r for r in rows if r.startswith(('attach ', 'reattach '))]
    if (not attaches or rows[0] != attaches[0] or not rows[0].startswith('attach ') or
            sum(r.startswith('attach ') for r in attaches) != 1 or
            sum(r.startswith('stop ') for r in rows) != 1 or not rows[-1].startswith('stop ')):
        raise RuntimeError('Expected one completed milestone A audit (attach through stop).')
    # Installed sets can change on state restore; their sums are upper bounds on
    # distinct slots reached over the entire session, not distinct install counts.
    exact_limit = promoted_limit = 0
    for row in attaches:
        info = fields(row)
        if (info.get('disc'), info.get('revision'), info.get('profile'), info.get('audit_first')) != (
                cs.DISC_ID, cs.VERSION, 'milestone-a', '1'):
            raise RuntimeError('Not an audited milestone A session on the supported revision. Rebuild the v3 host.')
        if any(not re.fullmatch(r'[0-9]+', info.get(k,'')) for k in ('promoted_whole','exact')) or int(info['promoted_whole']) > int(info['exact']):
            raise RuntimeError('Invalid milestone A installation counters.')
        exact_limit += int(info['exact'])
        promoted_limit += int(info['promoted_whole'])
    stop = fields(rows[-1])
    keys = ('calls', 'distinct', 'audited', 'mismatches', 'invalid_accesses', 'promoted_calls',
            'promoted_distinct', 'promoted_audited', 'vfpu_calls')
    if any(not re.fullmatch(r'[0-9]+', stop.get(k, '')) for k in keys):
        raise RuntimeError('Missing or invalid milestone A stop counters. Rebuild the v3 host.')
    c = {k: int(stop[k]) for k in keys}
    if c['mismatches'] or c['invalid_accesses'] or any(r.startswith(('quarantined ', 'ERROR:')) for r in rows):
        raise RuntimeError('Milestone A audit reported a discrepancy.')
    if not promoted_limit or not c['promoted_calls']:
        raise RuntimeError('No evidence of a newly admitted routine being installed and reached; milestone A was not exercised.')
    if not (0 < c['audited'] == c['distinct'] <= min(c['calls'], exact_limit) and
            0 < c['promoted_audited'] == c['promoted_distinct'] <= min(c['distinct'], promoted_limit) and
            c['promoted_distinct'] <= c['promoted_calls'] <= c['calls'] and
            c['distinct'] - c['promoted_distinct'] <= c['calls'] - c['promoted_calls'] and
            c['vfpu_calls'] <= c['promoted_calls']):
        raise RuntimeError('Incomplete first-call evidence in milestone A counters.')
    return c


def verify_disc(image,data):
    print('Reading every sector of your disc image (read only; this may take a few minutes)...',flush=True)
    last=[0]
    def progress(n,total):
        if n-last[0]>=total//10 or n==total:last[0]=n;print(f'  {100*n//total:3d}%  {n*2048:,} / {total*2048:,} bytes',flush=True)
    rec=cs.verify(image,progress)
    cfg=cs.read_config(data);cfg['disc']=rec;cs.save_config(data,cfg)
    print('Complete disc verified. All data matches the USA v1.02 image.',flush=True);return rec

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('image',nargs='?',help='USA revision 1.02 .cso/.iso (default: the disc remembered by the launcher)')
    ap.add_argument('--state',help='resume a PPSSPP save-state snapshot (advanced; snapshots are not game saves)')
    execution=ap.add_mutually_exclusive_group()
    execution.add_argument('--compat',action='store_true',help='explicitly disable AOT for this run')
    execution.add_argument('--milestone-a',action='store_true',help='try the experimental word-merge/VFPU leaves (separate cache; live runs always audit)')
    ap.add_argument('--native',action='store_true',help='force the native hybrid even if the launcher is set to compatibility')
    ap.add_argument('--audit',action='store_true',help='compare the first live call of each native routine/sequence to the interpreter')
    ap.add_argument('--verify-full',action='store_true',help='verify every sector of the disc image, then remember it')
    ap.add_argument('--fullscreen',action='store_true',help='start full screen for this run (desktop resolution)')
    ap.add_argument('--windowed',action='store_true',help='start in a window for this run')
    ap.add_argument('--display-mode',choices=cs.DISPLAY_MODES,dest='display_mode',help='windowed or fullscreen (set by the launcher)')
    ap.add_argument('--width',type=int,help='window width in pixels (windowed mode)')
    ap.add_argument('--height',type=int,help='window height in pixels (windowed mode)')
    ap.add_argument('--render',choices=cs.RENDER_CHOICES,help='render scale: auto, or 1..5 (1 = 480x272)')
    ap.add_argument('--vsync',dest='vsync',action='store_true',default=None,help='force vsync on')
    ap.add_argument('--no-vsync',dest='vsync',action='store_false',help='force vsync off')
    ap.add_argument('--no-backup',action='store_true',help='skip the automatic save backup for this session')
    ap.add_argument('--build-only',action='store_true',help='check the disc and compile, without starting the player')
    ap.add_argument('--rebuild',action='store_true',help='discard the cached native library and recompile')
    ap.add_argument('--data',type=Path,default=ROOT/'Play-Data',help='user-owned build cache, saves, settings and logs')
    a=ap.parse_args()
    if platform.machine().lower() not in ('x86_64','amd64') or (not WIN and not sys.platform.startswith('linux')):raise ValueError('This packaged player targets x86-64 Windows and Linux.')
    if sys.version_info < (3,11):raise ValueError('Use Python 3.11 or newer, or the bundled Windows launcher.')
    data=a.data.expanduser().resolve();cfg=cs.read_config(data)
    if a.image:image=Path(a.image)
    elif cfg.get('disc') and Path(cfg['disc']['path']).is_file():image=Path(cfg['disc']['path'])
    else:image=Path(pick()) if not (a.verify_full and not sys.stdin.isatty()) else None
    if not image:return 0
    image=image.expanduser().resolve()
    rec=verify_disc(image,data) if a.verify_full else cfg.get('disc')
    print('Checking your original disc image (read only)...',flush=True)
    boot,_,disc=read_title(image);print(f"{disc['title']} | {disc['disc_id']} v{disc['revision']}",flush=True)
    verified=cs.cached_ok(rec) and rec.get('path')==rec['stamp']['path']==str(image)
    if verified:print('This image is the fully verified USA v1.02 disc (all sectors match).',flush=True)
    elif a.milestone_a and not a.build_only:
        raise ValueError('A milestone A mission audit requires a verified image. Re-run with --verify-full and your disc path.')
    elif isinstance(rec,dict) and rec.get('sha256')==cs.LOGICAL_HASH:
        print('The boot program matches, but this file does not match the saved verification. Verify this image to confirm every sector.',flush=True)
    else:print('Boot program matches. Use "Verify entire disc" in the launcher once to confirm every sector.',flush=True)
    state=None
    if a.state:
        state=cs.safe_state(data,a.state);print('Resuming save-state snapshot: '+state.name+'\n(This is a runtime snapshot, not an in-game save.)',flush=True)
    mode='compat' if a.compat or (cfg.get('mode')=='compat' and not (a.native or a.milestone_a)) else 'hybrid'
    cache=data/'native'/ARCH
    if a.milestone_a:
        cache=cache/'milestone-a'
        print('Experimental milestone A: live runs need the rebuilt hybrid host and use first-call auditing.',flush=True)
    native=None if mode=='compat' else ensure_native(boot,cache,a.rebuild,milestone_a=a.milestone_a)
    if a.build_only:return 0
    runtime=ROOT/'runtime'
    exe=runtime/('PPSSPPWindows64.exe' if WIN else 'PPSSPPSDL');(data/'logs').mkdir(parents=True,exist_ok=True)
    if not exe.is_file():raise ValueError('Missing hybrid runtime. Extract the entire ZIP, or see the runtime build instructions.')
    if not WIN and not os.access(exe,os.X_OK):exe.chmod(exe.stat().st_mode|0o100)
    stick=cs.stick(data).parent
    settings=stick/'PSP/SYSTEM';settings.mkdir(parents=True,exist_ok=True)
    ini=settings/'ppsspp.ini'
    if not ini.exists():ini.write_text(DEFAULT_INI,encoding='utf-8')
    display=prepare_display(ini,cfg,a)
    controls=settings/'controls.ini'
    if not controls.exists():controls.write_text('; No mapping section: use the platform defaults on first launch.\n',encoding='utf-8')
    if native:set_hybrid_cpu(ini)
    if cfg.get('auto_backup',True) and not a.no_backup:
        try:
            b=cs.backup(data)
            if b:print('Save backup: '+str(b),flush=True)
        except (OSError,ValueError) as e:print('Could not update the automatic save backup: '+str(e),flush=True)
    log=data/'logs'/('session-'+time.strftime('%Y%m%d-%H%M%S')+'-'+str(os.getpid())+'.txt')
    env={k:v for k,v in os.environ.items() if k not in ('BP_AOT_PATH','BP_AOT_LOG','BP_AOT_AUDIT')}
    if native:env.update(BP_AOT_PATH=str(native),BP_AOT_LOG=str(log),BP_AOT_AUDIT='1' if a.audit or a.milestone_a else '0')
    env['XDG_CONFIG_HOME']=str(data/'config')
    if WIN:
        # This runtime and its settings are private to the kit, not any system install.
        (runtime/'installed.txt').write_text(str(stick)+'\n',encoding='utf-8')
    print(('Playing in hybrid mode (local AOT + PPSSPP).\nNative counters: '+str(log)) if native else 'Playing in compatibility-only mode (no local AOT).',flush=True)
    print('In-game saves: '+str(stick/'PSP/SAVEDATA')+'\nControls: Z accept / X back, I J K L move, Space pause menu, Esc runtime menu.',flush=True)
    cmd=[str(exe),'--pause-menu-exit']
    if display['mode']=='windowed':cmd.append('--windowed')
    if state:cmd.append('--state='+str(state))
    cmd.append(str(image))
    rc=subprocess.run(cmd,env=env,cwd=runtime).returncode
    if rc:raise RuntimeError(f'Runtime exited with status {rc}. See README.md > Troubleshooting.')
    if native:
        rows=log.read_text(errors='replace').splitlines() if log.is_file() else []
        if a.milestone_a:
            try:counters=milestone_counters(rows)
            except RuntimeError as exc:raise RuntimeError(f'{exc} See {log}') from exc
            print(f"Milestone A: {counters['promoted_audited']:,} newly admitted routines audited; "
                  f"{counters['promoted_calls']:,} calls to them ({counters['vfpu_calls']:,} to VFPU-move routines).",flush=True)
        else:
            last=next((s for s in reversed(rows) if s.startswith(('sample ','stop '))),'')
            counters=dict(re.findall(r'(\w+)=(\d+)',last))
            if not any('exact=' in s for s in rows) or not int(counters.get('calls',0)):
                raise RuntimeError('No native execution recorded. Was the player closed before boot? Check '+str(log)+'.')
        print(f"Native execution recorded: {int(counters['calls']):,} calls, {int(counters['distinct']):,} distinct entries.",flush=True)
        if int(counters.get('mismatches',0)) or int(counters.get('invalid_accesses',0)):
            print('The native bridge reported a discrepancy. Keep the session log; try --compat to compare.',file=sys.stderr)
    rows=cs.checkpoints(data)
    if rows:print('Latest in-game save: '+rows[0][2]+'  ('+rows[0][1].name+')',flush=True)
    return 0

if __name__=='__main__':
    try:sys.exit(main())
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,zlib.error,InterruptedError) as e:print('Play error:',e,file=sys.stderr);sys.exit(2)
