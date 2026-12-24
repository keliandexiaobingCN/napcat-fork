#!/usr/bin/env python3
"""pltcall.py — 通过 .rela.plt 解析导入名，找出所有调用指定 PLT 桩的函数入口

用途：没有旧版二进制时，用"谁调用了 send/recv 系统调用"反推收发包 hook 目标。

用法:
  python pltcall.py <elf>                          # 列出所有 PLT 桩名与地址
  python pltcall.py <elf> --calls send recv        # 列出调用这些函数的 FDE 函数
  python pltcall.py <elf> --calls send --detail    # 附带每个调用点的偏移
  python pltcall.py <elf> --grep send              # 只筛 PLT 名字
"""
import struct
import sys

sys.path.insert(0, __file__.rsplit("\\", 1)[0].rsplit("/", 1)[0])
from fdes import Elf  # noqa: E402


def parse_plt(e):
    """返回 [(plt_addr, import_name)]，用 .rela.plt 的顺序 + .plt 布局推算"""
    rela = e.sec(".rela.plt")
    plt = e.sec(".plt")
    dynsym = e.sec(".dynsym")
    dynstr = e.sec(".dynstr")
    if not (rela and plt and dynsym):
        return []
    rb = e.sec_bytes(".rela.plt")
    sb = e.sec_bytes(".dynsym")
    strb = e.sec_bytes(".dynstr")

    def sym_name(idx):
        o = idx * 24
        name_off = struct.unpack_from("<I", sb, o)[0]
        end = strb.find(b"\0", name_off)
        return strb[name_off:end].decode("ascii", "replace")

    n = rela["size"] // 24
    # .plt 第一项是 PLT0(保留)，之后每个桩 16 字节
    plt_ent = 16
    base = plt["addr"] + plt_ent
    out = []
    for i in range(n):
        o = i * 24
        r_info = struct.unpack_from("<Q", rb, o + 8)[0]
        symidx = r_info >> 32
        out.append((base + i * plt_ent, sym_name(symidx)))
    return out


def text_bl_targets(e):
    """扫描 .text，返回 [(insn_va, target_va)]，只收 BL 立即数目标"""
    txt = e.sec(".text")
    b = e.sec_bytes(".text")
    base = txt["addr"]
    out = []
    for o in range(0, len(b) - 3, 4):
        w = struct.unpack_from("<I", b, o)[0]
        if (w & 0xFC000000) == 0x94000000:      # BL
            imm = w & 0x03FFFFFF
            if imm & 0x02000000:
                imm -= 0x04000000
            out.append((base + o, base + o + imm * 4))
    return out


def fde_map(e):
    """{函数起始: (长度)}，并建立按地址查找的入口集合"""
    from fdes import parse_eh_frame_ranges
    r = parse_eh_frame_ranges(e)
    return r


def containing(ranges, va):
    """在 FDE 列表里找包含 va 的函数"""
    lo, hi = 0, len(ranges) - 1
    # ranges 未必有序，先过滤 .text 再线性二分不稳，用简单索引
    best = None
    for st, ln in ranges:
        if st <= va < st + ln:
            if best is None or st > best[0]:
                best = (st, ln)
    return best


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    e = Elf(sys.argv[1])
    plts = parse_plt(e)

    if "--grep" in sys.argv:
        k = sys.argv[sys.argv.index("--grep") + 1].lower()
        plts = [(a, n) for a, n in plts if k in n.lower()]

    if "--calls" not in sys.argv:
        print("PLT 桩共 %d 个：" % len(plts))
        for a, n in plts[:400]:
            print("  0x%08X  %s" % (a, n))
        return

    wanted = []
    i = sys.argv.index("--calls") + 1
    while i < len(sys.argv) and not sys.argv[i].startswith("--"):
        wanted.append(sys.argv[i])
        i += 1

    # 找出这些名字对应的 PLT 地址
    addr2name = {a: n for a, n in plts}
    targets = {}
    for a, n in plts:
        short = n.split("@")[0]
        if short in wanted:
            targets[a] = short
    if not targets:
        raise SystemExit("没找到 PLT 桩: %s" % wanted)

    print("目标 PLT:")
    for a, n in sorted(targets.items()):
        print("  0x%08X  %s" % (a, n))

    bls = text_bl_targets(e)
    print("\n.text 内 BL 总数: %d" % len(bls))

    hits = {}
    for src, dst in bls:
        if dst in targets:
            hits.setdefault(dst, []).append(src)

    ranges = fde_map(e)
    print("FDE 函数数: %d\n" % len(ranges))

    for dst, srcs in sorted(hits.items(), key=lambda x: -len(x[1])):
        print("=== %s (0x%08X)  被调用 %d 次 ===" % (addr2name[dst], dst, len(srcs)))
        funcs = {}
        for s in srcs:
            fn = containing(ranges, s)
            if fn:
                funcs.setdefault(fn, []).append(s)
        print("  涉及 %d 个函数" % len(funcs))
        if "--detail" in sys.argv:
            for fn, ss in list(funcs.items())[:200]:
                print("    func 0x%08X len=%-6d  调用点 %d: %s" % (
                    fn[0], fn[1], len(ss),
                    ", ".join("+0x%X" % (x - fn[0]) for x in ss[:8])))
        else:
            for fn in list(funcs)[:200]:
                print("    func 0x%08X len=%-6d" % (fn[0], fn[1]))


if __name__ == "__main__":
    main()
