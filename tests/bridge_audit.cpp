// Synthetic bridge conformance test, PPSSPP 1.20.4. GPL-2.0-or-later.
// Runs the actual bridge's module link, exact match, first-call audit and reports.
// Only instruction semantics come from PPSSPP: guest RAM, SFO identity, replacement
// dispatcher, clock and display are fixtures. This is NOT a boot or a mission log.
#include <algorithm>
#include <array>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <string>
#include <vector>
#include "Core/HLE/ReplaceTables.h"
#include "Core/MemMap.h"
#include "Core/System.h"
#include "Core/MIPS/MIPSInt.h"
#include "Core/MIPS/MIPSIntVFPU.h"

static const ReplacementTableEntry entries[1] = {};
#include "host.inc"

static void require(bool ok, const char *message) {
    if (!ok) { std::fprintf(stderr, "FAIL: %s\n", message); std::exit(1); }
}

MIPSState::MIPSState() = default;
MIPSState::~MIPSState() = default;
MIPSState mipsr4k;
MIPSState *currentMIPS = &mipsr4k;
u8 voffset[128];
ParamSFOData g_paramSFO;
std::string ParamSFOData::GetDiscID() { return "ULUS10128"; }
std::string ParamSFOData::GetValueString(std::string_view key) const { return key == "DISC_VERSION" ? "1.02" : ""; }
int __DisplayGetFlipCount() { return 0; }
int __DisplayGetNumVblanks() { return 0; }
int MIPSGetInstructionCycleEstimate(MIPSOpcode) { return 1; }
bool GetVFPUCtrlMask(int, u32 *) { std::abort(); } // must never select a control-register move

static constexpr u32 textStart = 0x08804000, ramStart = 0x08860000;
static std::vector<u32> code;
static std::map<u32, u32> replacements;
static bool WriteReplaceInstruction(u32 addr, int index) {
    return replacements.emplace(addr, MIPS_EMUHACK_CALL_REPLACEMENT | index).second;
}
static std::array<u8, 128> ram;
template<typename T> static u8 *ptr(u32 addr) {
    u32 off = (addr & 0x3fffffff) - ramStart;
    require(off <= ram.size()-sizeof(T), "outside fixture RAM");
    return ram.data()+off;
}
template<typename T> static T load(u32 addr) { T v; std::memcpy(&v, ptr<T>(addr), sizeof(v)); return v; }
template<typename T> static void store(T v, u32 addr) { std::memcpy(ptr<T>(addr), &v, sizeof(v)); }
namespace Memory {
    u32 g_MemorySize = RAM_NORMAL_SIZE;
    Opcode Read_Instruction(u32 addr, bool resolve) {
        auto it = replacements.find(addr);
        if (!resolve && it != replacements.end()) return Opcode(it->second);
        require(!(addr & 3), "unaligned opcode read");
        return Opcode(code.at((addr-textStart)/4));
    }
    Opcode Read_Opcode_JIT(u32 addr) { return Read_Instruction(addr, false); }
    u8 Read_U8(u32 a) { return load<u8>(a); }
    u16 Read_U16(u32 a) { return load<u16>(a); }
    u32 Read_U32(u32 a) { return load<u32>(a); }
    void Write_U8(u8 v, u32 a) { store(v,a); }
    void Write_U16(u16 v, u32 a) { store(v,a); }
    void Write_U32(u32 v, u32 a) { store(v,a); }
}

// Route ONLY our fixture opcodes. This switch implements no instruction semantics.
void MIPSInterpret(MIPSOpcode op) {
    switch (op.encoding >> 26) {
    case 0: require(op.encoding == 0, "expected nop"); return MIPSInt::Int_ShiftType(op);
    case 9: return MIPSInt::Int_IType(op);
    case 18: return MIPSInt::Int_Mftv(op);
    case 34: case 38: case 42: case 46: return MIPSInt::Int_ITypeMem(op);
    default: std::abort();
    }
}

static void exercise(const BP_Leaf &e, ReplaceFunc run, unsigned seed) {
    for (unsigned j=0; j<ram.size(); ++j) ram[j] = u8((seed+37)*j);
    for (unsigned j=0; j<32; ++j) mipsr4k.r[j] = (j+seed)*0x7654321u;
    for (unsigned j=0; j<128; ++j) mipsr4k.vi[j] = (seed & 1 ? 0xff800001u : 0x80000000u) + j;
    for (unsigned j=0; j<16; ++j) mipsr4k.vfpuCtrl[j] = j+seed+1; // non-default prefixes
    mipsr4k.r[0] = 0;
    mipsr4k.r[4] = ramStart+32+(seed & 3);
    mipsr4k.r[5] = mipsr4k.r[4] | 0x40000000u; // same underlying RAM, distinct guest address
    mipsr4k.pc = textStart + e.offset;
    auto before = mipsr4k;
    auto beforeMem = ram;
    for (u32 j=0; j<e.count; ++j) {
        // Like the replacement dispatcher, leave the return itself to the host;
        // the delay-slot instruction DOES execute. Fetch from the independent ELF text.
        if (j != e.count-2) MIPSInterpret(Memory::Read_Instruction(textStart+e.offset+4*j, true));
    }
    auto expected = mipsr4k;
    auto expectedMem = ram;
    mipsr4k = before; ram = beforeMem;
    require(run() == int(e.count), "wrong fixture cycle charge");
    require(mipsr4k.pc == before.pc && ram == expectedMem &&
            !std::memcmp(mipsr4k.r, expected.r, sizeof(expected.r)) &&
            !std::memcmp(mipsr4k.vi, expected.vi, sizeof(expected.vi)) &&
            !std::memcmp(mipsr4k.vfpuCtrl, expected.vfpuCtrl, sizeof(expected.vfpuCtrl)), "state differs from PPSSPP");
}

int main(int argc, char **argv) {
    using namespace BPAot;
    require(argc == 4, "expected synthetic text, alignment, test mode");
    FILE *f = std::fopen(argv[1], "rb");
    require(f, "cannot open fixture text");
    u32 word;
    while (std::fread(&word, sizeof(word), 1, f) == 1) code.push_back(word);
    require(std::feof(f) && !code.empty(), "cannot read fixture text");
    std::fclose(f);
    unsigned seed = std::stoul(argv[2]);
    const bool unmatched = !strcmp(argv[3], "unmatched"), faulty = !strcmp(argv[3], "lane-fault");
    if (unmatched) { // Change just the return delay slot; this entire VFPU leaf must stay uninstalled.
        auto it = std::find(code.begin(), code.end(), 0x4862007fu);
        require(it != code.end(), "missing fixture move"); *it ^= 1;
    }
    for (unsigned i=0; i<128; ++i) voffset[i] = ((i & 28) << 2) | ((i & 3) << 2) | (i >> 5);
    BPInstallAOT(textStart+0x9e61c, "Engine");
    require(link3 && leaves && auditFirst && slots.size()==3 && matched==(unmatched ? 2u : 3u), "incorrect exact installs");

    // Negative control: change only a lane the fixture never copies back to GPRs.
    BP_HostV3 bad = api3;
    if (faulty) {
        bad.write_lane = [](u32 lane, u32 bits) { writeLane(lane, bits ^ (lane == 35)); };
        u32 n = 0; require(link3(&bad, &n) == leaves && n==3, "could not bind negative control");
    }
    for (u32 i=0; i<slots.size(); ++i) {
        const BP_Leaf &e = leaves[i];
        require(e.kind != BP_SPAN && e.count >= 2 && e.count <= 64, "unexpected fixture table");
        const auto *entry = lookup(i);
        if (unmatched && e.kind == BP_VFPU_WHOLE) { require(!entry, "accepted mismatched delay slot"); continue; }
        require(entry && replacements.at(textStart+e.offset)==(MIPS_EMUHACK_CALL_REPLACEMENT | u32(ARRAY_SIZE(entries)+i)),
                "no replacement for exact routine");
        if (faulty && e.kind != BP_VFPU_WHOLE) continue;
        exercise(e, entry->replaceFunc, seed);   // first call: interpreter result survives
        exercise(e, entry->replaceFunc, seed+4); // direct native state, unless quarantined
        if (faulty) require(slots[i].bad, "lane error not quarantined");
    }
    closeSession();  // write the real stop counters; the Python test checks the log
}
