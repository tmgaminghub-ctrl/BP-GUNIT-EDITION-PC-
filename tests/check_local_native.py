#!/usr/bin/env python3
"""Optional offline native-code differential test. Pass ONLY a module you built yourself.
Runs all admitted entries with synthetic CPU/RAM contexts; does not boot the game.
"""
import ctypes as C, random, sys
from pathlib import Path
U=C.c_uint32;P=C.POINTER(U);F=C.CFUNCTYPE;MASK=0xffffffff
Begin=F(C.c_void_p,U);End=F(C.c_int,U);Read=F(U,U,U);Write=F(None,U,U,U);Run=F(C.c_int)
class Host(C.Structure):_fields_=[('abi',U),('begin',Begin),('end',End),('read',Read),('write',Write)]
ReadLane=F(U,U);WriteLane=F(None,U,U)
class HostV3(C.Structure):_fields_=[('base',Host),('read_lane',ReadLane),('write_lane',WriteLane)]
class Rec(C.Structure):_fields_=[('off',U),('n',U),('kind',U),('words',P),('run',Run)]

def signed(v,n):return (v^(1<<(n-1)))-(1<<(n-1))
def ref(w,r,read,write,lanes=None):
    op=w>>26;s=w>>21&31;t=w>>16&31;d=w>>11&31;sh=w>>6&31;fn=w&63;a=r[s];b=r[t];im=w&65535;si=signed(im,16)
    if op==0:
        if fn==8:assert w==0x03e00008;return
        if fn in (0,2,3,4,6,7):
            amt=(a&31) if fn in (4,6,7) else sh
            if fn in (0,4):v=b<<amt
            elif fn in (3,7):v=signed(b,32)>>amt
            elif (fn==2 and s==1) or (fn==6 and sh==1):v=(b>>amt)|(b<<((-amt)&31))
            else:v=b>>amt
        elif fn==10:v=a if b==0 else r[d]
        elif fn==11:v=a if b!=0 else r[d]
        elif fn==22:v=32-a.bit_length()
        elif fn==23:v=32-(MASK^a).bit_length()
        elif fn==33:v=a+b
        elif fn==35:v=a-b
        elif fn==36:v=a&b
        elif fn==37:v=a|b
        elif fn==38:v=a^b
        elif fn==39:v=~(a|b)
        elif fn==42:v=signed(a,32)<signed(b,32)
        elif fn==43:v=a<b
        elif fn==44:v=max(signed(a,32),signed(b,32))
        elif fn==45:v=min(signed(a,32),signed(b,32))
        else:raise ValueError(('unknown special',hex(w)))
        reg=d
    elif op==31:
        if fn==32 and sh in (2,3):
            bb=b.to_bytes(4,'little');v=int.from_bytes(bb[::-1] if sh==3 else bytes([bb[1],bb[0],bb[3],bb[2]]),'little');reg=d
        elif fn==32 and sh in (16,24):
            bits=8 if sh==16 else 16;v=signed(b&((1<<bits)-1),bits);reg=d
        elif fn==32 and sh==20:v=int(f'{b:032b}'[::-1],2);reg=d
        elif fn==0:v=(a>>sh)&((1<<(d+1))-1);reg=t
        elif fn==4:
            mask=((1<<(d-sh+1))-1)<<sh;v=(b&~mask)|((a<<sh)&mask);reg=t
        else:raise ValueError(('unknown special3',hex(w)))
    elif op == 18:
        if w & 0xff80 or s not in (3,7) or lanes is None:
            raise ValueError(('not a scalar VFPU data move', hex(w)))
        lane=w&127
        if s==7:lanes[lane]=b;return
        v=lanes[lane];reg=t
    elif op in (34,38,42,46):
        # Independent LE byte-slice specification, not the C helper's shift tables.
        addr=(a+si)&MASK; base=addr&~3; k=addr&3
        mem=bytearray(read(base,4).to_bytes(4,'little')); rb=bytearray(b.to_bytes(4,'little'))
        if op==34:rb[3-k:]=mem[:k+1]       # lwl
        elif op==38:rb[:4-k]=mem[k:]        # lwr
        else:
            if op==42:mem[:k+1]=rb[3-k:]    # swl
            else:mem[k:]=rb[:4-k]           # swr
            write(base,int.from_bytes(mem,'little'),4);return
        v=int.from_bytes(rb,'little');reg=t
    elif op in (32,33,35,36,37,40,41,43):
        width={32:1,33:2,35:4,36:1,37:2,40:1,41:2,43:4}[op];addr=(a+si)&MASK
        if op in (40,41,43):write(addr,b,width);return
        v=read(addr,width);reg=t
        if op in (32,33):v=signed(v,width*8)
    else:
        reg=t
        if op==9:v=a+si
        elif op==10:v=signed(a,32)<si
        elif op==11:v=a<(si&MASK)
        elif op==12:v=a&im
        elif op==13:v=a|im
        elif op==14:v=a^im
        elif op==15:v=im<<16
        else:raise ValueError(('unknown opcode',hex(w)))
    if reg:r[reg]=int(v)&MASK

def memory():
    mem={}
    def read(a,n):
        return sum(mem.get((a+j)&MASK,(((a+j)*0x45d9f3b)>>15)&255)<<(8*j) for j in range(n))
    def write(a,v,n):
        for j in range(n):mem[(a+j)&MASK]=v>>(8*j)&255
    return mem,read,write

def check(path):
    lib=C.CDLL(str(Path(path).resolve())); reg=(U*32)();native,r1,w1=memory();oracle,r2,w2=memory();track=[-1,-1]
    def begin(i):track[0]=i;return C.addressof(reg)
    def end(i):track[1]=i;return 0
    link=getattr(lib,'bp_link_v3',None);extended=link is not None
    base=Host(0x42500301 if extended else 0x42500202,Begin(begin),End(end),Read(r1),Write(w1))
    lanes=[0]*128
    if extended:
        host=HostV3(base,ReadLane(lanes.__getitem__),WriteLane(lanes.__setitem__))
    else:
        link=lib.bp_link_v2;host=base
    link.argtypes=[C.POINTER(type(host)),P];link.restype=C.POINTER(Rec)
    n=U();table=link(C.byref(host),C.byref(n));assert table and 0<n.value<=65536
    rand=random.Random(0xb011e7);total=0;cases=0
    for i in range(n.value):
        e=table[i];assert 0<=e.kind<=(2 if extended else 1) and 2<=e.n<=64
        ops=list(e.words[:e.n]);total+=e.n
        for mode in range(7 if extended else 3):
            # Distinct random values, alias-heavy pointers, then signed/unsigned boundaries.
            if mode==0:rr=[rand.getrandbits(32) for _ in range(32)]
            elif mode==1:rr=[0x08870000+4*rand.randrange(3) for _ in range(32)]
            elif mode==2:rr=[rand.choice([0,1,0x7fffffff,0x80000000,MASK]) for _ in range(32)]
            else:rr=[0x087ff000+mode-3 for _ in range(32)]  # all four byte offsets
            rr[0]=0;reg[:]=rr;native.clear();oracle.clear();track[:]=[-1,-1]
            # Seed every lane in VFPU leaves, including signed zero and NaN payloads.
            vv=None
            if e.kind==2:
                vv=[rand.getrandbits(32) for _ in lanes] if mode<2 else [
                    (0x80000000,0x7fc01234,0x7f801234,1)[(lane+mode)%4] for lane in range(128)]
                lanes[:]=vv
            for w in ops:ref(w,rr,r2,w2,vv)
            e.run();cases+=1
            if list(reg)!=rr or native!=oracle or track!=[i,i] or (vv is not None and lanes!=vv):
                raise AssertionError(f'difference at +0x{e.off:06x}, context {mode}')
    state='register/VFPU/memory' if extended else 'register/memory'
    print(f'PASS: {n.value:,} entries; {total:,} instruction positions; {cases:,} {state} comparisons; no differences.')
    return n.value,total,cases
if __name__=='__main__':check(sys.argv[1])
