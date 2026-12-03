#!/usr/bin/env python3
"""Package a built kit without ever walking user saves, build caches or a disc.
Usage: python3 rebuild/package.py STAGED-KIT /path/to/release.zip
"""
import hashlib,shutil,sys,tarfile,zipfile
from pathlib import Path
ROOT_FILES=['START HERE.txt','README.md','CONTRIBUTING.md','THIRD-PARTY.md','LICENSE.txt','Play Bulletproof.exe','Play on Linux.sh','play.py']
TREES=['bin','bridge','docs','guide','launcher','rebuild','scripts','tests','toolkit','tools','vendor','runtime/assets','.github/workflows']
REQUIRED=['runtime/PPSSPPWindows64.exe','runtime/PPSSPPSDL','source/runtime-source.tar.xz',
          'runtime/assets/compat.ini','runtime/assets/lang/en_US.ini','runtime/assets/font_atlas.zim',
          'bin/linux-x64/allegrexrecomp','bin/windows-x64/allegrexrecomp.exe','bridge/bp_abi.h',
          'toolkit/include/psprecomp/recomp_rt.h','toolkit/tools/allegrexrecomp/emit.c','toolkit/LICENSE',
          'vendor/tinycc-win64/tcc.exe','vendor/tinycc-win64/lib/libtcc1-64.a','vendor/tinycc-win64/COPYING.txt',
          'vendor/tinycc-linux-x64/tcc','vendor/tinycc-linux-x64/COPYING.txt','vendor/source/tinycc-0.9.27.tar.gz',
          'vendor/python-win64/pythonw.exe','vendor/python-win64/LICENSE.txt','vendor/python-win64/DLLs/_tkinter.pyd',
          'launcher/campaign.py','tools/emitter.py','tools/leaves.py']
FORBIDDEN={'installed.txt','engine-leaves.dll','engine-leaves.so','kevlar.bin','eboot.bin','boot.bin','levels.txt',
           'umd_data.bin','build.json','campaign-launcher.json'}
GAME_EXT={'.cso','.iso','.pmf','.at3','.ppst','.prx','.pbp','.elf'}

def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def check_name(rel):
    if (rel.name.lower() in FORBIDDEN or rel.suffix.lower() in GAME_EXT or
            {part.lower() for part in rel.parts} & {'play-data','psp_game','savedata','ppsspp_state'}):
        raise ValueError('Unexpected test or disc artifact in packaged tree: '+str(rel))

def check_source_archive(archive):
    with tarfile.open(archive, 'r|*') as src:
        for member in src:check_name(Path(member.name))

def files(root):
    fs={root/p for p in ROOT_FILES+REQUIRED}
    for directory in TREES:
        for p in (root/directory).rglob('*'):
            if not p.is_file() or any(x in ('.git','__pycache__') for x in p.parts) or p.suffix=='.pyc' or p.name.endswith('~'):continue
            check_name(p.relative_to(root))
            fs.add(p)
    for p in fs:
        if not p.is_file() or p.is_symlink():raise ValueError('Missing file or unsupported link: '+str(p))
    return sorted(fs,key=lambda p:p.relative_to(root).as_posix())

def main(root,output):
    root=root.resolve();fs=files(root)
    for archive in ('source/runtime-source.tar.xz','vendor/source/tinycc-0.9.27.tar.gz'):
        check_source_archive(root/archive)
    manifest=root/'SHA256SUMS.txt';manifest.write_bytes(''.join(sha(p)+'  '+p.relative_to(root).as_posix()+'\n' for p in fs).encode('utf-8'))
    with zipfile.ZipFile(output,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=7) as z:
        for p in sorted([*fs,manifest],key=lambda p:p.relative_to(root).as_posix()):
            name=p.relative_to(root).as_posix();info=zipfile.ZipInfo('Bulletproof PC/'+name,(2000,1,1,0,0,0));info.create_system=3;info.external_attr=((0o100755 if p.stat().st_mode&0o111 else 0o100644)<<16);info.compress_type=zipfile.ZIP_STORED if p.suffix.lower() in ('.xz','.bz2','.png','.zip','.jpg','.mp4') else zipfile.ZIP_DEFLATED
            with z.open(info,'w') as out,p.open('rb') as f:shutil.copyfileobj(f,out,1024*1024)
    with zipfile.ZipFile(output) as z:
        bad=z.testzip()
        if bad:raise ValueError('ZIP integrity failure: '+bad)
        print(f'{len(z.infolist())} files, {output.stat().st_size:,} bytes, SHA-256 {sha(output)}',flush=True)
if __name__=='__main__':main(Path(sys.argv[1]),Path(sys.argv[2]))
