"""Select bounded, single-exit leaves from andyst-dev/allegrexrecomp's emitted C.
Not a disassembler/translator. The bodies are copied from the emitter verbatim.
Only CPU/register aliases, memory access and the entry/return convention are adapted.
"""
import re, struct
from dataclasses import dataclass
from pathlib import Path
from prx import BASE

ALLOWED=set(('nop addu subu and or xor nor slt sltu max min movz movn addiu slti sltiu '
             'andi ori xori lui sll srl sra rotr sllv srlv srav rotrv clz clo seb seh wsbh '
             'wsbw bitrev ext ins lb lbu lh lhu lw sb sh sw').split())
# These extensions are for complete, opt-in routines only. Spans remain scalar.
MERGES = {'lwl', 'lwr', 'swl', 'swr'}
VFPU_MOVES = {'mfv', 'mtv'}
MILESTONE_ALLOWED = ALLOWED | MERGES | VFPU_MOVES
BODY=re.compile(r'^static void psp_body_([0-9A-F]{8})\(uint32_t _entry\) \{\n(.*?)^\}',re.M|re.S)
INS=re.compile(r'/\* ([0-9A-F]{8})  (\S+)\s*(.*?)\s*\*/')

def admissible(addr,body,allowed=ALLOWED):
    op=INS.findall(body)
    if not 2<=len(op)<=64 or [int(x[0],16) for x in op]!=list(range(addr,addr+4*len(op),4)):
        return False
    if op[-2][1:]!=('jr','$ra') or any(x[1] not in allowed for x in op[:-2]+op[-1:]):return False
    if all(x[1] in ('nop','jr') for x in op):return False
    # No alternate entry, tail/indirect call, trap, write to RA or hidden state.
    if any(x in body for x in ('switch (','goto ','psp_func_','psp_at_','psp_dispatch','psp_unimplemented','psp_cpu.','psp_syscall','r_ra =')):return False
    if body.count('return;')!=1 or not body.rstrip().endswith('return;'):return False
    return True

# Extract only a single whitelist-matched, straight-line emitter statement per opcode.
# Do not swallow branch/delay control which can follow the statement on later lines.
SIMPLE=re.compile(r'/\* ([0-9A-F]{8})  (\S+)[^\n]*?\*/\n[ \t]*([^\n]*)')
STMT=re.compile(r'(?:;|(?:if \(r_\w+ [!=]= 0\) )?r_\w+ = [\w\s,()+<>&|~^=\-]+;|psp_write(?:8|16|32)\([\w\s,()+\-]+\);)')

def span_groups(source,covered,heads):
    lines={}; heads=set(heads)
    for m in SIMPLE.finditer(source):
        addr=int(m[1],16);op=m[2];line=m[3].strip()
        if op.startswith(('b','j')) and op not in ('bitrev','break'):heads.add(addr+8)
        if addr in covered or op not in ALLOWED or not STMT.fullmatch(line):continue
        if addr in lines and lines[addr]!=line:raise ValueError('Inconsistent emitter output at '+hex(addr))
        lines[addr]=line
    buf=[]
    for addr in sorted(lines):
        if buf and (addr!=buf[-1]+4 or addr in heads or len(buf)>=24):
            if len(buf)>=4:yield buf[0],[lines[i] for i in buf]
            buf=[]
        buf.append(addr)
    if len(buf)>=4:yield buf[0],[lines[i] for i in buf]

def check_moves(body, addr, words, registers):
    """Do not alias a control/interlock encoding to a data move. Check the emitted
    operands against the relocated word before exposing any live VFPU state."""
    for m in INS.finditer(body):
        op = m[2]
        if op not in VFPU_MOVES:
            continue
        word = words[(int(m[1], 16) - addr) // 4]
        encoding = 0x48600000 if op == 'mfv' else 0x48e00000
        rt, lane = (word >> 16) & 31, word & 127
        if op == 'mtv':
            statement = f'psp_mtv({lane}, {registers[rt]});'
        else:
            statement = f'{registers[rt]} = psp_mfv({lane});' if rt else ';'
        next_line = body[m.end():].partition('\n')[2].partition('\n')[0].strip()
        if word & 0xffe0ff80 != encoding or next_line != statement:
            raise ValueError('VFPU data move disagrees with ELF at ' + m[1])


@dataclass(frozen=True, slots=True)
class Entry:
    addr: int
    words: tuple
    code: str
    span: bool = False
    promoted: bool = False
    moves: int = 0


def select_local(source, header, fixed, *, milestone_a=False):
    """Plan the exact same disjoint entries for measurement and compilation."""
    # Read file bias from the fixed ELF instead of assuming a constant header length.
    ph=struct.unpack_from('<I',fixed,28)[0];typ,offset,vaddr,_,filesz=struct.unpack_from('<IIIII',fixed,ph)
    if typ!=1 or vaddr!=BASE:raise ValueError('Unrecognized fixed engine layout')
    aliases=re.findall(r'^#define (r_\w+)\s+psp_cpu\.r\[(\d+)\]$',header,re.M)
    registers = {int(n): r for r, n in aliases}
    if len(aliases) != 32 or set(registers) != set(range(32)) or len(set(registers.values())) != 32:
        raise ValueError('Unsupported emitter/register layout')
    if milestone_a and '#define PSPRECOMP_SCALAR_VFPU_MOVES 1' not in header.splitlines():
        raise ValueError('Milestone A needs the updated emitter. See guide/MILESTONE-A.md.')
    def words_at(addr, n):
        off = addr - BASE
        if off < 0 or off % 4 or off + 4*n > filesz:
            raise ValueError('AOT range outside fixed text segment')
        return struct.unpack_from(f'<{n}I', fixed, offset+off)

    entries = []; covered = set(); heads = set()
    for m in BODY.finditer(source):
        addr=int(m[1],16);heads.add(addr);body=m[2]
        if not admissible(addr,body,MILESTONE_ALLOWED if milestone_a else ALLOWED):continue
        ops = [ins[1] for ins in INS.findall(body)]
        words=words_at(addr,len(ops))
        if words[-2]!=0x03e00008:raise ValueError('Return/delay slot disagreement')
        moves = sum(op in VFPU_MOVES for op in ops)
        if moves:
            check_moves(body, addr, words, registers)
        positions = range(addr, addr + 4*len(words), 4)
        if not covered.isdisjoint(positions):
            raise ValueError('Overlapping whole routines')
        covered.update(positions)
        entries.append(Entry(addr, words, m[0], promoted=bool(moves or MERGES.intersection(ops)), moves=moves))
    for addr, stmts in span_groups(source, covered, heads):
        entries.append(Entry(addr, words_at(addr, len(stmts)), '\n'.join(stmts), span=True))
    if len(entries)>65536:raise ValueError('Invalid AOT count')
    return registers, entries


def selection_counts(entries):
    spans = sum(e.span for e in entries)
    return dict(leaves=len(entries)-spans, spans=spans,
                guest_instructions_in_leaves=sum(len(e.words) for e in entries if not e.span),
                guest_instructions_in_spans=sum(len(e.words) for e in entries if e.span),
                promoted_whole=sum(e.promoted for e in entries), vfpu_whole=sum(bool(e.moves) for e in entries),
                vfpu_move_positions=sum(e.moves for e in entries))


def emit_local(source,header,fixed,out,*,milestone_a=False):
    registers, entries = select_local(source, header, fixed, milestone_a=milestone_a)
    if not entries:raise ValueError('Invalid AOT count')
    # Include mem.h declarations before the macros, then the inline merge helpers
    # after them. Their aligned reads/writes must use the same host/audit overlay.
    h=['#include "bp_abi.h"','#include <psprecomp/mem.h>',
       'static const BP_Host *host;', 'static uint32_t *bp_regs;',
       '#define PSP_ENTER(a) ((void)0)','#define PSP_MARK(a) ((void)0)',
       '#define PSP_SP_CHECK(a) ((void)0)','#define PSP_SP_ENTER() ((void)0)']
    h += [f'#define {r} bp_regs[{n}]' for n,r in registers.items()]
    for bits in (8,16,32):
        h += [f'#define psp_read{bits}(a) ((uint{bits}_t)host->read((a),{bits//8}))',
              f'#define psp_write{bits}(a,v) host->write((a),(uint{bits}_t)(v),{bits//8})']
    h.append('#include <psprecomp/recomp_rt.h>')
    if milestone_a:
        h += ['#define psp_mfv(lane) (((const BP_HostV3 *)host)->read_lane(lane))',
              '#define psp_mtv(lane,bits) (((const BP_HostV3 *)host)->write_lane(lane,bits))']
    rows = []
    for i, e in enumerate(entries):
        wrap = f'static int wrap_{i}(void) {{ bp_regs=host->begin({i});'
        if e.span:
            h.extend([wrap, e.code, f'return host->finish({i}); }}'])
        else:
            h.extend([e.code, wrap + f' psp_body_{e.addr:08X}(0x{e.addr:08X}u); return host->finish({i}); }}'])
        h.append(f'static const uint32_t code_{i}[]={{'+','.join(f'0x{w:08x}u' for w in e.words)+'};')
        kind = 'BP_SPAN' if e.span else 'BP_VFPU_WHOLE' if e.moves else 'BP_WHOLE'
        rows.append(f'{{ {e.addr-BASE}u, {len(e.words)}u, {kind}, code_{i}, wrap_{i} }},')
    h+=['static const BP_Leaf leaves[]={',*rows,'};']
    if milestone_a:
        h += ['BP_EXPORT const BP_Leaf *bp_link_v3(const BP_HostV3 *h, uint32_t *n) {',
              ' if (!h || !n || h->base.abi!=BP_ABI_V3 || !h->read_lane || !h->write_lane) return 0;',
              ' host=&h->base;']
    else:
        h += ['BP_EXPORT const BP_Leaf *bp_link_v2(const BP_Host *h, uint32_t *n) {',
              ' if (!h || !n || h->abi!=BP_ABI) return 0;', ' host=h;']
    h.append(' *n=sizeof(leaves)/sizeof(leaves[0]); return leaves; }')
    Path(out).write_text('\n'.join(h)+'\n',encoding='utf-8')
    return selection_counts(entries)
