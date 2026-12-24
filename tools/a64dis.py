#!/usr/bin/env python3
"""最小 AArch64 反汇编器：只为读 MoeHoo InitHook 的控制流服务。"""
import struct
import sys

TEXT_OFF, TEXT_ADDR = 0x19BF0, 0x19BF0
RO_OFF, RO_SIZE = 0x3F640, 916216


class EA:
    def __init__(self, path):
        self.d = open(path, "rb").read()
        self.ro = self.d[RO_OFF:RO_OFF + RO_SIZE]
        self._syms()
        self._plt()

    def _syms(self):
        d = self.d
        shoff = struct.unpack_from("<Q", d, 0x28)[0]
        ent = struct.unpack_from("<H", d, 0x3A)[0]
        num = struct.unpack_from("<H", d, 0x3C)[0]
        sidx = struct.unpack_from("<H", d, 0x3E)[0]
        SH = [struct.unpack_from("<IIQQQQIIQQ", d, shoff + i * ent) for i in range(num)]
        shstr = SH[sidx]

        def nm(o):
            e = d.index(b"\0", shstr[4] + o)
            return d[shstr[4] + o:e].decode()

        self.S = {nm(s[0]): s for s in SH}
        self.names = {}
        for name, s in self.S.items():
            if name != ".symtab":
                continue
            strt = self.S[".strtab"]
            for k in range(1, s[5] // 24):
                n, info, _o, _sh, val, _sz = struct.unpack_from("<IBBHQQ", d, s[4] + k * 24)
                if not n:
                    continue
                e = d.index(b"\0", strt[4] + n)
                self.names.setdefault(val, d[strt[4] + n:e].decode("ascii", "replace"))

    def _plt(self):
        d = self.d
        dynsym, dynstr = self.S[".dynsym"], self.S[".dynstr"]

        def dsym(i):
            o = dynsym[4] + i * 24
            n, _i, _o, _s, _v, _z = struct.unpack_from("<IBBHQQ", d, o)
            if not n:
                return f"sym{i}"
            e = d.index(b"\0", dynstr[4] + n)
            return d[dynstr[4] + n:e].decode("ascii", "replace")

        rel = self.S[".rela.plt"]
        got2name = {}
        for k in range(rel[5] // 24):
            off, info, _a = struct.unpack_from("<QQq", d, rel[4] + k * 24)
            got2name[off] = dsym(info >> 32)

        plt = self.S[".plt"]
        self.pl = {}
        for n in range(plt[5] // 16):
            a = plt[3] + n * 16
            base = None
            got = None
            for j in range(4):
                w = struct.unpack_from("<I", d, plt[4] + (a - plt[3]) + j * 4)[0]
                if (w & 0x9F000000) == 0x90000000:
                    rd = w & 0x1F
                    immlo = (w >> 29) & 3
                    immhi = (w >> 5) & 0x7FFFF
                    imm = (immhi << 2) | immlo
                    if imm & (1 << 20):
                        imm -= 1 << 21
                    base = ((a + j * 4) & ~0xFFF) + (imm << 12)
                elif (w & 0xFFC00000) == 0xF9400000 and base is not None:
                    got = base + ((w >> 10) & 0xFFF) * 8
            if got is not None:
                self.pl[a] = got2name.get(got, f"GOT@0x{got:x}")

    def w(self, a):
        return struct.unpack_from("<I", self.d, TEXT_OFF + (a - TEXT_ADDR))[0]

    def cstr(self, addr):
        if not (RO_OFF <= addr < RO_OFF + RO_SIZE):
            return None
        o = addr - RO_OFF
        e = self.ro.find(b"\0", o)
        try:
            return self.ro[o:e].decode("ascii")
        except UnicodeDecodeError:
            return None

    def label(self, t):
        if t in self.pl:
            return self.pl[t]
        n = self.names.get(t)
        if n:
            return n
        # 可能是 PLT 的别名（全局符号走 PLT）
        if t in self.pl:
            return self.pl[t]
        return f"sub_{t:x}"

    def blt(self, a, x):
        i = x & 0x3FFFFFF
        if i & (1 << 25):
            i -= 1 << 26
        return a + (i << 2)

    def dis(self, a):
        x = self.w(a)
        rd, rn = x & 0x1F, (x >> 5) & 0x1F
        rt = (x >> 5) & 0x1F

        if x == 0xD65F03C0:
            return "RET"
        if x == 0xD503201F:
            return "NOP"
        if (x & 0xFC000000) == 0x94000000:
            t = self.blt(a, x)
            return f"BL  0x{t:x}  <{self.label(t)}>"
        if (x & 0xFFFFFC1F) == 0xD63F0000:
            return f"BLR x{rn}"
        if (x & 0xFFFFFC1F) == 0xD61F0000:
            return f"BR  x{rn}"
        if (x & 0xFC000000) == 0x14000000:
            i = x & 0x3FFFFFF
            if i & (1 << 25):
                i -= 1 << 26
            return f"B   0x{a + (i << 2):x}"
        if (x & 0xFF000010) == 0x54000000:
            cond = x & 0xF
            i = (x >> 5) & 0x7FFFF
            if i & (1 << 18):
                i -= 1 << 19
            return f"B.{COND[cond]} 0x{a + (i << 2):x}"
        if (x & 0xFFC00000) == 0xB4000000:
            i = (x >> 5) & 0x7FFFF
            if i & (1 << 18):
                i -= 1 << 19
            return f"CBZ x{rt}, 0x{a + (i << 2):x}"
        if (x & 0xFFC00000) == 0xB5000000:
            i = (x >> 5) & 0x7FFFF
            if i & (1 << 18):
                i -= 1 << 19
            return f"CBNZ x{rt}, 0x{a + (i << 2):x}"
        if (x & 0x7F000000) == 0x35000000:
            i = (x >> 5) & 0x7FFFF
            if i & (1 << 18):
                i -= 1 << 19
            return f"CBNZ w{rt}, 0x{a + (i << 2):x}"
        if (x & 0x7F000000) == 0x34000000:
            i = (x >> 5) & 0x7FFFF
            if i & (1 << 18):
                i -= 1 << 19
            return f"CBZ  w{rt}, 0x{a + (i << 2):x}"
        if (x & 0x9F000000) == 0x90000000:
            immlo = (x >> 29) & 3
            immhi = (x >> 5) & 0x7FFFF
            imm = (immhi << 2) | immlo
            if imm & (1 << 20):
                imm -= 1 << 21
            return f"ADRP x{rd}, 0x{((a & ~0xFFF) + (imm << 12)):x}"
        if (x & 0xFF800000) == 0x91000000:
            return f"ADD  x{rd}, x{rn}, #0x{(x >> 10) & 0xFFF:x}"
        if (x & 0xFF800000) == 0x51000000:
            return f"SUB  w{rd}, w{rn}, #0x{(x >> 10) & 0xFFF:x}"
        if (x & 0xFFC00000) == 0xF9400000:
            return f"LDR  x{rd}, [x{rn}, #0x{((x >> 10) & 0xFFF) * 8:x}]"
        if (x & 0xFFC00000) == 0xB9400000:
            return f"LDR  w{rd}, [x{rn}, #0x{((x >> 10) & 0xFFF) * 4:x}]"
        if (x & 0xFFC00000) == 0xF9000000:
            return f"STR  x{rt}, [x{rn}, #0x{((x >> 10) & 0xFFF) * 8:x}]"
        if (x & 0xFFC00000) == 0xB9000000:
            return f"STR  w{rt}, [x{rn}, #0x{((x >> 10) & 0xFFF) * 4:x}]"
        if (x & 0xFF200000) == 0xAA000000:
            return f"MOV  x{rd}, x{(x >> 16) & 0x1F}"
        if (x & 0xFF200000) == 0x2A000000:
            return f"MOV  w{rd}, w{(x >> 16) & 0x1F}"
        if (x & 0xFF800000) == 0x71000000:
            return f"CMP  w{rn}, #0x{(x >> 10) & 0xFFF:x}"
        if (x & 0xFF800000) == 0xF1000000:
            return f"CMP  x{rn}, #0x{(x >> 10) & 0xFFF:x}"
        if (x & 0xFFC00000) == 0xEB000000:
            return f"SUBS x{rd}, x{rn}, x{(x >> 16) & 0x1F}"
        if (x & 0xFFE0FC00) == 0xD341FC00:
            return f"LSR  x{rd}, x{rn}, #{(x >> 16) & 0x3F}"
        if (x & 0x7FE0FC00) == 0x53007C00:
            return f"LSR  w{rd}, w{rn}, #{(x >> 16) & 0x1F}"
        if (x & 0xFF800000) == 0x52800000 or (x & 0xFF800000) == 0xD2800000:
            sf = (x >> 31) & 1
            imm = (x >> 5) & 0xFFFF
            hw = (x >> 21) & 3
            val = imm << (16 * hw)
            return f"MOV  {'x' if sf else 'w'}{rd}, #0x{val:x}"
        if (x & 0xFF800000) == 0x12800000 or (x & 0xFF800000) == 0x92800000:
            sf = (x >> 31) & 1
            imm = (x >> 5) & 0xFFFF
            val = (~(imm << 0)) & (0xFFFFFFFFFFFFFFFF if sf else 0xFFFFFFFF)
            return f"MOV  {'x' if sf else 'w'}{rd}, #0x{val & 0xFFFF:x} (neg)"
        if (x & 0xFFC00000) == 0xA9000000:
            return f"STP  x{rt}, x{(x >> 10) & 0x1F}, [x{rn}, #0x{((x >> 15) & 0x7F) * 8:x}]"
        if (x & 0xFFC00000) == 0xA9400000:
            return f"LDP  x{rt}, x{(x >> 10) & 0x1F}, [x{rn}, #0x{((x >> 15) & 0x7F) * 8:x}]"
        return f".word 0x{x:08x}"


COND = ["EQ", "NE", "HS", "LO", "MI", "PL", "VS", "VC",
        "HI", "LS", "GE", "LT", "GT", "LE", "AL", "NV"]


def main():
    e = EA("work/y/package/files/napcat/native/packet/MoeHoo.linux.arm64.node")
    start, end = int(sys.argv[1], 16), int(sys.argv[2], 16)

    # 先收集所有 ADRP+ADD 得到的字符串地址，标注在对应指令上
    regs = {}
    str_at = {}
    for a in range(start, end, 4):
        x = e.w(a)
        if (x & 0x9F000000) == 0x90000000:
            rd = x & 0x1F
            immlo = (x >> 29) & 3
            immhi = (x >> 5) & 0x7FFFF
            imm = (immhi << 2) | immlo
            if imm & (1 << 20):
                imm -= 1 << 21
            regs[rd] = ((a & ~0xFFF) + (imm << 12))
        elif (x & 0xFF800000) == 0x91000000:
            rd, rn = x & 0x1F, (x >> 5) & 0x1F
            if rn in regs:
                addr = regs[rn] + ((x >> 10) & 0xFFF)
                s = e.cstr(addr)
                if s and len(s) >= 4 and s.isprintable():
                    str_at[a] = s

    # 找出所有指向字符串的 BL（napi_throw_error / napi_create_string_utf8 参数）
    print(f"区域 0x{start:x} .. 0x{end:x}")
    print("=" * 96)
    for a in range(start, end, 4):
        x = e.w(a)
        # LDR xN,[x31,#off] 指向栈上字符串指针 —— 这里只标 ADRP/ADD 命中的
        if a in str_at:
            # 往前找最近的 MOV x1, ... / BL
            r = a
            for k in range(1, 6):
                p = a - k * 4
                pw = e.w(p)
                if (pw & 0xFC000000) == 0x94000000:
                    r = p
                    break
            nxt = ""
            for k in range(1, 6):
                p = a + k * 4
                pw = e.w(p)
                if (pw & 0xFC000000) == 0x94000000:
                    t = e.blt(p, pw)
                    nxt = f"   --> {e.label(t)}"
                    break
            print(f"  0x{a:06x}  {e.dis(a):34s}  \033[93m\"{str_at[a]}\"\033[0m{nxt}")
        else:
            print(f"  0x{a:06x}  {e.dis(a)}")


if __name__ == "__main__":
    main()
