#!/usr/bin/env python3
"""fdes.py — 从 .eh_frame_hdr 枚举 wrapper.node 里所有函数的起始地址与长度

用途：没有旧版二进制可做差分时，用函数边界 + 长度/形状筛选候选 hook 目标。

用法:
  python fdes.py <elf>                     # 概要统计
  python fdes.py <elf> --len 208           # 列出长度恰为 208 的函数
  python fdes.py <elf> --len 200 216       # 长度区间
  python fdes.py <elf> --near 0x4AF347C 0x200000   # 某地址附近
  python fdes.py <elf> --at 0x4AF347C      # 该地址是否正好是函数入口
"""
import struct
import sys


class Elf:
    PT_LOAD = 1
    SHT_NOBITS = 8

    def __init__(self, path):
        self.data = open(path, "rb").read()
        d = self.data
        assert d[:4] == b"\x7fELF", "not ELF"
        assert d[4] == 2, "not ELF64"
        self.e_shoff = struct.unpack_from("<Q", d, 0x28)[0]
        self.e_shentsize = struct.unpack_from("<H", d, 0x3A)[0]
        self.e_shnum = struct.unpack_from("<H", d, 0x3C)[0]
        self.e_shstrndx = struct.unpack_from("<H", d, 0x3E)[0]
        self.e_phoff = struct.unpack_from("<Q", d, 0x20)[0]
        self.e_phentsize = struct.unpack_from("<H", d, 0x36)[0]
        self.e_phnum = struct.unpack_from("<H", d, 0x38)[0]

        # section headers
        self.sh = []
        for i in range(self.e_shnum):
            o = self.e_shoff + i * self.e_shentsize
            name, typ, flags, addr, off, size = struct.unpack_from("<IIQQQQ", d, o)
            self.sh.append(
                dict(name_off=name, type=typ, flags=flags, addr=addr, off=off, size=size)
            )
        # section name string table
        strtab = self.sh[self.e_shstrndx]
        self.shstr = d[strtab["off"]: strtab["off"] + strtab["size"]]
        for s in self.sh:
            s["name"] = self._str(s["name_off"])

        # program headers
        self.ph = []
        for i in range(self.e_phnum):
            o = self.e_phoff + i * self.e_phentsize
            typ, flags, off, vaddr, paddr, filesz, memsz, align = struct.unpack_from(
                "<IIQQQQQQ", d, o
            )
            self.ph.append(dict(type=typ, flags=flags, off=off, vaddr=vaddr,
                                filesz=filesz, memsz=memsz))

    def _str(self, off):
        end = self.shstr.find(b"\0", off)
        return self.shstr[off:end].decode("ascii", "replace")

    def sec(self, name):
        for s in self.sh:
            if s["name"] == name:
                return s
        return None

    def sec_bytes(self, name):
        s = self.sec(name)
        if s is None:
            return b""
        return self.data[s["off"]: s["off"] + s["size"]]

    def va_to_off(self, va):
        for p in self.ph:
            if p["type"] != self.PT_LOAD:
                continue
            if p["vaddr"] <= va < p["vaddr"] + p["filesz"]:
                return p["off"] + (va - p["vaddr"])
        return None

    def off_to_va(self, off):
        """返回 file offset 对应的运行时 vaddr（取第一个覆盖它的 PT_LOAD）"""
        for p in self.ph:
            if p["type"] != self.PT_LOAD:
                continue
            if p["off"] <= off < p["off"] + p["filesz"]:
                return p["vaddr"] + (off - p["off"])
        return None

    def sec_of_va(self, va):
        for s in self.sh:
            if s["type"] == self.SHT_NOBITS:
                continue
            if s["addr"] and s["addr"] <= va < s["addr"] + s["size"]:
                return s["name"]
        return None


def le(b, o, n):
    return int.from_bytes(b[o:o + n], "little")


def enc_size(enc):
    """DWARF 编码 -> 该编码值的字节数；0 表示省略"""
    fmt = enc & 0x0F
    return {
        0x00: 8,   # absptr (assume 8)
        0x01: 2,   # uleb128 -> variable, 调用方处理
        0x02: 2,
        0x03: 4,
        0x04: 8,
        0x09: 2,   # sleb128 -> variable
        0x0A: 2,
        0x0B: 4,
        0x0C: 8,
    }.get(fmt, 4)


def read_enc(b, o, enc):
    """读取一个 DW_EH_PE 编码的值，返回 (value, new_offset)。
    对于 pcrel 编码，返回的是未加基址的原始值，基址由调用方处理。"""
    fmt = enc & 0x0F
    if fmt == 0x00:                    # absptr (8)
        return le(b, o, 8), o + 8
    if fmt == 0x01:                    # uleb128
        return read_uleb(b, o)
    if fmt == 0x02:                    # udata2
        return le(b, o, 2), o + 2
    if fmt == 0x03:                    # udata4
        return le(b, o, 4), o + 4
    if fmt == 0x04:                    # udata8
        return le(b, o, 8), o + 8
    if fmt == 0x09:                    # sleb128
        return read_sleb(b, o)
    if fmt == 0x0A:                    # sdata2
        v = le(b, o, 2)
        if v & 0x8000:
            v -= 0x10000
        return v, o + 2
    if fmt == 0x0B:                    # sdata4  ← 本文件用的
        v = le(b, o, 4)
        if v & 0x80000000:
            v -= 0x100000000
        return v, o + 4
    if fmt == 0x0C:                    # sdata8
        v = le(b, o, 8)
        if v & 0x8000000000000000:
            v -= 0x10000000000000000
        return v, o + 8
    raise ValueError("unsupported enc 0x%02X" % enc)


def read_uleb(b, o):
    r = 0
    s = 0
    while True:
        c = b[o]
        o += 1
        r |= (c & 0x7F) << s
        if not (c & 0x80):
            return r, o
        s += 7


def read_sleb(b, o):
    r = 0
    s = 0
    while True:
        c = b[o]
        o += 1
        r |= (c & 0x7F) << s
        s += 7
        if not (c & 0x80):
            if c & 0x40:
                r -= 1 << s
            return r, o


def parse_eh_frame_hdr(e):
    """返回 [(func_va, fde_va), ...]"""
    s = e.sec(".eh_frame_hdr")
    if s is None or s["size"] == 0:
        return []
    b = e.sec_bytes(".eh_frame_hdr")
    if len(b) < 4:
        return []
    version, eh_ptr_enc, cnt_enc, tab_enc = b[0], b[1], b[2], b[3]
    off = 4
    _, off = read_enc(b, off, eh_ptr_enc)
    cnt, off = read_enc(b, off, cnt_enc)
    out = []
    # table entries: datarel(sdata4) pairs of (initial_location, fde_address)
    step = enc_size(tab_enc) * 2
    for i in range(cnt):
        o = off + i * step
        if o + step > len(b):
            break
        try:
            loc, o1 = read_enc(b, o, tab_enc & 0x0F | 0x10)
            fde, o2 = read_enc(b, o1, tab_enc & 0x0F | 0x10)
        except Exception:
            break
        out.append((loc, fde))
    return out


def parse_eh_frame_ranges(e):
    """直接遍历 .eh_frame 的 CIE/FDE，返回 [(func_start_va, length), ...]"""
    s = e.sec(".eh_frame")
    if s is None:
        return []
    b = e.sec_bytes(".eh_frame")
    base_va = s["addr"]
    out = []
    o = 0
    n = len(b)
    cie_enc = {}
    cie_ptr = 0
    while o + 4 <= n:
        length = le(b, o, 4)
        if length == 0:
            break
        if length == 0xFFFFFFFF:
            break  # 64-bit 扩展格式，本文件不用
        body = o + 4
        end = body + length
        if end > n:
            break
        cid = le(b, body, 4)
        if cid == 0:
            # CIE
            cie_ptr = o
            p = body + 4
            ver = b[p]
            p += 1
            aug_end = b.find(b"\0", p)
            aug = b[p:aug_end].decode("ascii", "replace")
            p = aug_end + 1
            if "eh" in aug:
                p += 8
            _, p = read_uleb(b, p)   # code align
            _, p = read_sleb(b, p)   # data align
            if ver == 1:
                p += 1
            else:
                _, p = read_uleb(b, p)   # return reg
            enc = 0
            if aug.startswith("z"):
                _, p = read_uleb(b, p)   # augmentation data length
                if "R" in aug:
                    enc = b[p]
                    p += 1
            cie_enc[cie_ptr] = enc
        else:
            # cid 字段位于 body，其值是「从该字段地址回退到 CIE」的 pcrel 偏移
            ipointer = body - cid
            enc = cie_enc.get(ipointer, 0)
            p = body + 4
            field_off = p                                  # 编码值的文件偏移
            raw_start, p = read_enc(b, p, enc if enc else 0x04)
            if enc & 0x10:                                 # DW_EH_PE_pcrel
                # 基址是「编码值字段自身的运行时地址」
                start = raw_start + base_va + field_off
            elif enc:
                start = raw_start
            else:
                start = raw_start + base_va
            fmt = (enc & 0x0F) if enc else 0x04
            if fmt in (0x0C, 0x04):
                rng = le(b, p, 8)
            elif fmt in (0x0A, 0x02):
                rng = le(b, p, 2)
            elif fmt in (0x09, 0x01):
                rng, _ = read_uleb(b, p)
            else:
                rng = le(b, p, 4)
            out.append((start, rng))
        o = end
    return out


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    e = Elf(sys.argv[1])

    ranges = parse_eh_frame_ranges(e)
    hdr = parse_eh_frame_hdr(e)

    print("文件            : %s" % sys.argv[1])
    print("大小            : %d" % len(e.data))
    print(".eh_frame FDE   : %d" % len(ranges))
    print(".eh_frame_hdr   : %d 项" % len(hdr))
    txt = e.sec(".text")
    print(".text           : addr=0x%X size=0x%X" % (txt["addr"], txt["size"]))

    if not ranges:
        print("\n(.eh_frame 解析为空，试试 --hdr 用 .eh_frame_hdr 表)")
        return

    starts = sorted(set(r for r, _ in ranges))
    print("唯一函数入口    : %d" % len(starts))

    lens = sorted(r for _, r in ranges)
    if lens:
        print("函数长度        : min=%d  median=%d  max=%d" % (
            lens[0], lens[len(lens) // 2], lens[-1]))

    if "--len" in sys.argv:
        i = sys.argv.index("--len")
        if len(sys.argv) > i + 2 and not sys.argv[i + 2].startswith("-"):
            lo, hi = int(sys.argv[i + 1]), int(sys.argv[i + 2])
        else:
            lo = hi = int(sys.argv[i + 1])
        hits = [(r, l) for r, l in ranges if lo <= l <= hi]
        print("\n长度 %d..%d 的函数 %d 个：" % (lo, hi, len(hits)))
        for r, l in sorted(hits)[:200]:
            print("  0x%08X  len=%-6d  %s" % (r, l, e.sec_of_va(r)))

    if "--at" in sys.argv:
        va = int(sys.argv[sys.argv.index("--at") + 1], 16)
        exact = [(r, l) for r, l in ranges if r == va]
        print("\n0x%08X 是否为函数入口: %s  section=%s" % (
            va, "YES %s" % exact if exact else "NO", e.sec_of_va(va)))
        cont = [(r, l) for r, l in ranges if r <= va < r + l]
        if cont:
            r, l = cont[0]
            print("  所在函数: 0x%08X len=%d 偏移 +0x%X" % (r, l, va - r))

    if "--near" in sys.argv:
        i = sys.argv.index("--near")
        va = int(sys.argv[i + 1], 16)
        rad = int(sys.argv[i + 2], 16) if len(sys.argv) > i + 2 else 0x1000
        hits = [(r, l) for r, l in ranges if abs(r - va) <= rad]
        print("\n0x%08X ±0x%X 内函数 %d 个：" % (va, rad, len(hits)))
        for r, l in sorted(hits)[:200]:
            print("  0x%08X  len=%-6d  %+d" % (r, l, r - va))


if __name__ == "__main__":
    main()
