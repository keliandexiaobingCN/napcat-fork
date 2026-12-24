#!/usr/bin/env python3
"""probe.py — 检查 ELF 里指定偏移处是什么

用法: python probe.py <elf文件> <偏移1> [偏移2 ...]
偏移可用 0x 开头十六进制。会分别按「虚拟地址」和「文件偏移」两种解释打印，
并顺带判断该处字节像不像 AArch64 代码。
"""
import struct
import sys


def load_phdrs(path):
    with open(path, "rb") as f:
        head = f.read(64)
        if head[:4] != b"\x7fELF":
            raise SystemExit("不是 ELF")
        ei_class = head[4]          # 1=32bit 2=64bit
        ei_data = head[5]           # 1=LE
        end = "<" if ei_data == 1 else ">"
        if ei_class == 2:
            e_phoff = struct.unpack_from(end + "Q", head, 0x20)[0]
            e_phentsize = struct.unpack_from(end + "H", head, 0x36)[0]
            e_phnum = struct.unpack_from(end + "H", head, 0x38)[0]
            f.seek(e_phoff)
            raw = f.read(e_phentsize * e_phnum)
            segs = []
            for i in range(e_phnum):
                off = i * e_phentsize
                p_type = struct.unpack_from(end + "I", raw, off)[0]
                if p_type != 1:     # PT_LOAD
                    continue
                p_offset = struct.unpack_from(end + "Q", raw, off + 0x08)[0]
                p_vaddr = struct.unpack_from(end + "Q", raw, off + 0x10)[0]
                p_filesz = struct.unpack_from(end + "Q", raw, off + 0x20)[0]
                p_memsz = struct.unpack_from(end + "Q", raw, off + 0x28)[0]
                p_flags = struct.unpack_from(end + "I", raw, off + 0x04)[0]
                segs.append((p_offset, p_vaddr, p_filesz, p_memsz, p_flags))
            return segs, ei_class, end
        else:
            raise SystemExit("当前只支持 64 位 ELF")


def looks_like_aarch64_code(b):
    """粗判：ARM64 常见函数开头是 stp x29,x30,[sp,#-N]! (fd 7b ?? a9) 或 sub sp"""
    if len(b) < 4:
        return False
    w = struct.unpack_from("<I", b, 0)[0]
    # stp x29,x30,[sp,#imm]!  0xA9Bxxxxx
    if (w & 0xFFC00000) == 0xA9800000:
        return True
    # stp x29,x30,[sp,#imm]   0xA90Bxxxx
    if (w & 0xFFC00000) == 0xA9000000:
        return True
    # sub sp,sp,#imm  0xD10xxxxx
    if (w & 0xFFC00000) == 0xD1000000:
        return True
    # 常见：str/ldr x29 等也算
    return False


def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    path = sys.argv[1]
    offs = [int(x, 16) if x.lower().startswith("0x") else int(x) for x in sys.argv[2:]]
    segs, ei_class, end = load_phdrs(path)

    import os
    size = os.path.getsize(path)
    print("文件: %s  (%d bytes, ELF%d)" % (path, size, 64 if ei_class == 2 else 32))
    print("PT_LOAD 段：")
    for (o, v, fs, ms, fl) in segs:
        perm = "".join(c if fl & b else "-" for c, b in zip("RWX", (4, 2, 1)))
        print("   off=0x%-9X vaddr=0x%-9X filesz=0x%-9X memsz=0x%-9X %s"
              "   [vaddr范围 0x%X - 0x%X]" % (o, v, fs, ms, perm, v, v + fs))
    print()

    with open(path, "rb") as f:
        for off in offs:
            print("=" * 70)
            print("请求偏移 0x%X (%d)" % (off, off))

            # A: 当作虚拟地址
            hit_v = None
            for (o, v, fs, ms, fl) in segs:
                if v <= off < v + fs:
                    hit_v = (o, v, fs, fl, "vaddr")
                    break
            # B: 当作文件偏移
            hit_f = None
            for (o, v, fs, ms, fl) in segs:
                if o <= off < o + fs:
                    hit_f = (o, v, fs, fl, "fileoff")
                    break

            for tag, hit in (("按虚拟地址解释", hit_v), ("按文件偏移解释", hit_f)):
                if not hit:
                    print("  %s: 不落在任何 PT_LOAD 段内" % tag)
                    continue
                o, v, fs, fl, _ = hit
                delta = off - (v if hit is hit_v else o)
                fo = o + delta
                perm = "".join(c if fl & b else "-" for c, b in zip("RWX", (4, 2, 1)))
                with open(path, "rb") as f:
                    f.seek(fo)
                    b = f.read(24)
                print("  %s: 文件位置 0x%X, 段权限 %s, delta=0x%X" % (tag, fo, perm, delta))
                print("      bytes: %s" % b.hex(" "))
                words = [struct.unpack_from("<I", b, i)[0] for i in range(0, len(b) - 3, 4)]
                print("      words: %s" % " ".join("%08x" % w for w in words))
                print("      像AArch64函数头: %s" % ("是" if looks_like_aarch64_code(b) else "否"))
            print()


if __name__ == "__main__":
    main()
