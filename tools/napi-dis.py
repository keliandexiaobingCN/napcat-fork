#!/usr/bin/env python3
"""反汇编 napi2native.linux.arm64.node 的指定函数（AArch64 最小解码器）。

该模块未 strip，带 .symtab 与 DWARF，因此可直接按符号名定位。
用法:
    napi-dis.py <elf> --sym InitContainerBypass [--words N]
    napi-dis.py <elf> --addr 0x25B1E8 [--words N]
    napi-dis.py <elf> --syms container module js
"""
import struct, sys, argparse

class ELF:
    def __init__(self, path):
        self.d = open(path, "rb").read()
        d = self.d
        shoff = struct.unpack_from("<Q", d, 0x28)[0]
        ent, num, sidx = struct.unpack_from("<HHH", d, 0x3A)
        self.SH = [struct.unpack_from("<IIQQQQIIQQ", d, shoff + i * ent) for i in range(num)]
        shstr = self.SH[sidx]
        def nm(o):
            e = d.index(b"\0", shstr[4] + o)
            return d[shstr[4] + o:e].decode()
        self.S = {nm(s[0]): s for s in self.SH}
        # symtab
        self.names = {}
        st = self.S.get(".symtab")
        if st:
            strt = self.S[".strtab"]
            for k in range(1, st[5] // 24):
                n, info, _o, _sh, val, _sz = struct.unpack_from("<IBBHQQ", d, st[4] + k * 24)
                if not n:
                    continue
                e = d.index(b"\0", strt[4] + n)
                self.names.setdefault(val, d[strt[4] + n:e].decode("ascii", "replace"))
        # PLT 映射
        self.pl = {}
        plt = self.S[".plt"]; rel = self.S[".rela.plt"]
        dynsym, dynstr = self.S[".dynsym"], self.S[".dynstr"]
        def dsym(i):
            o = dynsym[4] + i * 24
            n = struct.unpack_from("<I", d, o)[0]
            if not n: return f"sym{i}"
            e = d.index(b"\0", dynstr[4] + n)
            return d[dynstr[4] + n:e].decode("ascii", "replace")
        got2name = {}
        for k in range(rel[5] // 24):
            off, info, _a = struct.unpack_from("<QQq", d, rel[4] + k * 24)
            got2name[off] = dsym(info >> 32)
        for n in range(plt[5] // 16):
            a = plt[3] + n * 16
            base = got = None
            for j in range(4):
                w = struct.unpack_from("<I", d, plt[4] + n * 16 + j * 4)[0]
                if (w & 0x9F000000) == 0x90000000:
                    immlo = (w >> 29) & 3; immhi = (w >> 5) & 0x7FFFF
                    imm = (immhi << 2) | immlo
                    if imm & (1 << 20): imm -= 1 << 21
                    base = ((a + j * 4) & ~0xFFF) + (imm << 12)
                elif (w & 0xFFC00000) == 0xF9400000 and base is not None:
                    got = base + ((w >> 10) & 0xFFF) * 8
            if got is not None:
                self.pl[a] = got2name.get(got, f"GOT@0x{got:x}")

    def va2off(self, va):
        for s in self.SH:
            if s[3] and s[4] and s[3] <= va < s[3] + s[5]:
                return s[4] + (va - s[3])
        return None

    def w(self, va):
        o = self.va2off(va)
        return struct.unpack_from("<I", self.d, o)[0] if o is not None else None

    def cstr(self, va):
        o = self.va2off(va)
        if o is None: return None
        for s in self.SH:
            if s[4] <= o < s[4] + s[5]:
                e = self.d.find(b"\0", o)
                if e < 0 or e - o > 200: return None
                try: return self.d[o:e].decode("ascii")
                except UnicodeDecodeError: return None
        return None

    def label(self, t):
        if t in self.pl: return self.pl[t]
        for name, val in self.names.items():
            if val == t: return name.split("@@")[0]
        return None

    def bl(self, a, x):
        i = x & 0x3FFFFFF
        if i & (1 << 25): i -= 1 << 26
        return a + (i << 2)

def dis(elf, a, words):
    for i in range(words):
        pc = a + i * 4
        x = elf.w(pc)
        if x is None:
            print(f"  0x{pc:08X}  <unmapped>"); break
        rd, rn, rm = x & 0x1F, (x >> 5) & 0x1F, (x >> 16) & 0x1F
        ln = elf.label(pc)
        pre = f"\n{ln}:" if ln and i else ""
        if pre: print(pre)
        if (x & 0xFC000000) == 0x94000000:
            t = elf.bl(pc, x); lab = elf.label(t)
            print(f"  0x{pc:08X}  BL      0x{t:X}" + (f"  <{lab}>" if lab else ""))
        elif x == 0xD65F03C0:
            print(f"  0x{pc:08X}  RET")
        elif (x & 0xFFFFFC1F) == 0xD63F0000:
            print(f"  0x{pc:08X}  BLR     x{rn}")
        elif (x & 0xFFFFFC1F) == 0xD61F0000:
            print(f"  0x{pc:08X}  BR      x{rn}")
        elif (x & 0x7C000000) == 0x14000000:
            i25 = x & 0x3FFFFFF
            if i25 & (1 << 25): i25 -= 1 << 26
            t = pc + (i25 << 2); lab = elf.label(t)
            print(f"  0x{pc:08X}  B       0x{t:X}" + (f"  <{lab}>" if lab else ""))
        elif (x & 0xFF000010) == 0x54000000:
            i19 = (x >> 5) & 0x7FFFF
            if i19 & (1 << 18): i19 -= 1 << 19
            t = pc + (i19 << 2); lab = elf.label(t)
            print(f"  0x{pc:08X}  B.{cond(x & 0xF):5s} 0x{t:X}" + (f"  <{lab}>" if lab else ""))
        elif (x & 0x7F800000) == 0x71000000:
            imm = (x >> 10) & 0xFFF
            print(f"  0x{pc:08X}  CMP     x{rn}, #{imm}")
        elif (x & 0xFFC00000) == 0xF9400000:
            imm = ((x >> 10) & 0xFFF) * 8
            print(f"  0x{pc:08X}  LDR     x{rd}, [x{rn}, #{imm}]")
        elif (x & 0xFFC00000) == 0xB9400000:
            imm = ((x >> 10) & 0xFFF) * 4
            print(f"  0x{pc:08X}  LDR     w{rd}, [x{rn}, #{imm}]")
        elif (x & 0xFFC00000) == 0xF9000000:
            imm = ((x >> 10) & 0xFFF) * 8
            print(f"  0x{pc:08X}  STR     x{rd}, [x{rn}, #{imm}]")
        elif (x & 0xFFC00000) == 0x39000000:
            imm = (x >> 10) & 0xFFF
            print(f"  0x{pc:08X}  STRB    w{rd}, [x{rn}, #{imm}]")
        elif (x & 0x9F000000) == 0x90000000:
            immlo = (x >> 29) & 3; immhi = (x >> 5) & 0x7FFFF
            imm = (immhi << 2) | immlo
            if imm & (1 << 20): imm -= 1 << 21
            t = (pc & ~0xFFF) + (imm << 12)
            print(f"  0x{pc:08X}  ADRP    x{rd}, 0x{t:X}")
        elif (x & 0xFF800000) == 0x91000000:
            imm = (x >> 10) & 0xFFF
            if x & (1 << 22): imm <<= 12
            print(f"  0x{pc:08X}  ADD     x{rd}, x{rn}, #{imm}")
        elif (x & 0xFF800000) == 0x11000000:
            imm = (x >> 10) & 0xFFF
            print(f"  0x{pc:08X}  ADD     w{rd}, w{rn}, #{imm}")
        elif (x & 0xFFE0FFE0) == 0xAA0003E0:
            print(f"  0x{pc:08X}  MOV     x{rd}, x{rm}")
        elif (x & 0xFFC003FF) == 0x910003FD:
            print(f"  0x{pc:08X}  MOV     x{rd}, sp")
        elif (x & 0xFF8003FF) == 0xD10003FF:
            imm = (x >> 10) & 0xFFF
            if x & (1 << 22): imm <<= 12
            print(f"  0x{pc:08X}  SUB     sp, sp, #{imm}")
        elif (x & 0xFF8003FF) == 0x910003FF:
            imm = (x >> 10) & 0xFFF
            if x & (1 << 22): imm <<= 12
            print(f"  0x{pc:08X}  ADD     sp, sp, #{imm}")
        elif (x & 0xFFC07FFF) == 0xA9800000:
            imm = ((x >> 15) & 0x7F) * 8
            print(f"  0x{pc:08X}  STP     x{rd}, x{rn}, [sp, #{imm}]")
        elif (x & 0xFFC07FFF) == 0xA8C00000:
            imm = ((x >> 15) & 0x7F) * 8
            print(f"  0x{pc:08X}  LDP     x{rd}, x{rn}, [sp, #{imm}]")
        elif x == 0xD503201F:
            print(f"  0x{pc:08X}  NOP")
        else:
            print(f"  0x{pc:08X}  .word   0x{x:08X}")

def cond(c):
    return ["EQ","NE","CS","CC","MI","PL","VS","VC","HI","LS","GE","LT","GT","LE","AL","NV"][c]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("elf")
    ap.add_argument("--sym")
    ap.add_argument("--addr")
    ap.add_argument("--words", type=int, default=80)
    ap.add_argument("--syms")
    a = ap.parse_args()
    e = ELF(a.elf)

    if a.syms:
        kw = a.syms.lower()
        for val, name in sorted(e.names.items()):
            if kw in name.lower() and val:
                print(f"  0x{val:08X}  {name}")
        return

    if a.sym:
        hits = [(val, n) for val, n in e.names.items() if a.sym in n and val]
        if not hits:
            sys.exit(f"symbol not found: {a.sym}")
        val, name = sorted(hits)[0]
        print(f"=== {name} @ 0x{val:X} ===")
        dis(e, val, a.words)
    elif a.addr:
        start = int(a.addr, 16)
        print(f"=== 0x{start:X} ===")
        dis(e, start, a.words)

if __name__ == "__main__":
    main()
