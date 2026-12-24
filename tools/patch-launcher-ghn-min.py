#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
patch-launcher-ghn-min.py —— 最小改动版：让 libnapcat_launcher.so 导出 gethostname。

与前一版（DT_HASH + 扩展 PT_LOAD#1）的区别：
  那版在普通程序上验证通过，但 QQ/Electron 起不来。怀疑根因是
  (a) 把 DT_GNU_HASH 换成 DT_HASH，Electron 自己的 ELF 解析不认；
  (b) 扩展 PT_LOAD#1 的 filesz，吃掉了 .bss。

本版完全避开这两点：
  保持 .gnu.hash 结构，只改其中两项（chain 一项 + bloom 一位）。

可行性依据（实测计算）：
  hash("gethostname") = 0x64365624，% 17 = 4
  idx 64 原本也在 bucket 4（区间 [63,64,65]），是 FUNC、无重定位、
  名字槽位 117 字节（足够覆盖）。
  → 改名后 bucket 归属不变，只需更新 chain[64-57] 和对应 bloom 位。

改动清单：
  1. .dynstr[0x13B1]（idx64 的 st_name）写入 "gethostname"
  2. dynsym[64]: st_value=CODE, st_info=0x12 (GLOBAL|FUNC), shndx=.text, size
  3. .gnu.hash chain[7] = hash("gethostname")（链尾位 0，与原值一致）
  4. .gnu.hash bloom[0] |= 1<<36（否则 bloom 过滤直接判"不存在"）
  5. 扩展 PT_LOAD#0 的 filesz/memsz 到 0x4400（0x41b1 之后是纯 0 填充）
  6. 在 0x4200 写 gethostname 实现，0x4380 写目标主机名

  不碰 DT_HASH、不碰 PT_LOAD#1、不碰 .bss。

用法:
  python tools/patch-launcher-ghn-min.py <in.so> <out.so> [--name ubuntu-pc]
"""
import sys
import struct

CODE = 0x4200
FAKE_STR = 0x4380
NEW_FILESZ = 0x4400

IDX = 64
NAME_FILE_OFF = 0x13B1          # .dynstr 0xa98 + st_name 0x919
DYNSYM_OFF = 0x2D0
GH_OFF = 0x1F0
GH_NBUCKETS = 17
GH_SYMOFF = 57
GH_BLOOM_SIZE = 4


def movz(rd, imm16, hw=0):
    return 0xD2800000 | (hw << 21) | ((imm16 & 0xFFFF) << 5) | rd


def movn(rd, imm16, hw=0):
    return 0x12800000 | (hw << 21) | ((imm16 & 0xFFFF) << 5) | rd


def mov_reg(rd, rm):
    return 0xAA0003E0 | (rm << 16) | rd


def adr(rd, pc, target):
    o = target - pc
    return 0x10000000 | ((o & 3) << 29) | (((o >> 2) & 0x7FFFF) << 5) | rd


def sub_imm(rd, rn, imm):
    return 0xD1000000 | ((imm & 0xFFF) << 10) | (rn << 5) | rd


def add_imm(rd, rn, imm):
    return 0x91000000 | ((imm & 0xFFF) << 10) | (rn << 5) | rd


def cmp_reg(rn, rm):
    return 0xEB00001F | (rm << 16) | (rn << 5)


def bcond(pc, target, cond):
    return 0x54000000 | ((((target - pc) >> 2) & 0x7FFFF) << 5) | cond


def b(pc, target):
    return 0x14000000 | (((target - pc) >> 2) & 0x03FFFFFF)


def cbz(rt, pc, target):
    return 0xB4000000 | ((((target - pc) >> 2) & 0x7FFFF) << 5) | rt


def ldrb(rt, rn, rm):
    return 0x38606800 | (rm << 16) | (rn << 5) | rt


def strb(rt, rn, rm):
    return 0x38206800 | (rm << 16) | (rn << 5) | rt


def ret(reg=30):
    return 0xD65F0000 | (reg << 5)


COND_HS = 0x2
COND_LS = 0x9


def build_impl(nlen):
    ins = []
    pc = CODE

    def emit(w):
        nonlocal pc
        ins.append((pc, w))
        pc += 4

    fs = []
    c = len(ins); emit(0); fs.append((c, 1))
    c = len(ins); emit(0); fs.append((c, 0))

    emit(adr(2, pc, FAKE_STR))
    emit(movz(3, nlen))
    emit(sub_imm(4, 1, 1))
    emit(cmp_reg(3, 4))
    ls = len(ins); emit(0)
    emit(mov_reg(3, 4))
    ok = pc
    ins[ls] = (ins[ls][0], bcond(ins[ls][0], ok, COND_LS))

    emit(movz(5, 0))
    loop = pc
    emit(cmp_reg(5, 3))
    hs = len(ins); emit(0)
    emit(ldrb(6, 2, 5))
    emit(strb(6, 0, 5))
    emit(add_imm(5, 5, 1))
    emit(b(pc, loop))
    done = pc
    ins[hs] = (ins[hs][0], bcond(ins[hs][0], done, COND_HS))

    emit(strb(31, 0, 3))
    emit(movz(0, 0))
    emit(ret())

    fail = pc
    emit(movn(0, 0))
    emit(ret())

    for idx, reg in fs:
        va = ins[idx][0]
        ins[idx] = (va, cbz(reg, va, fail))
    return ins


def gnu_hash(name: bytes) -> int:
    h = 5381
    for c in name:
        h = (h * 33 + c) & 0xFFFFFFFF
    return h


def main():
    argv = sys.argv[1:]
    name = "ubuntu-pc"
    if "--name" in argv:
        i = argv.index("--name")
        name = argv[i + 1]
        argv = argv[:i] + argv[i + 2:]
    if len(argv) < 2:
        raise SystemExit(__doc__)
    src, dst = argv[0], argv[1]

    fake = name.encode() + b"\x00"
    if len(fake) > 16:
        raise SystemExit("hostname 太长")

    d = bytearray(open(src, "rb").read())

    # ---- 校验 ----
    phoff = struct.unpack_from("<Q", d, 0x20)[0]
    pe = struct.unpack_from("<H", d, 0x36)[0]
    pn = struct.unpack_from("<H", d, 0x38)[0]
    ph0 = None
    for i in range(pn):
        o = phoff + i * pe
        if struct.unpack_from("<I", d, o)[0] == 1:
            ph0 = o
            break
    if struct.unpack_from("<Q", d, ph0 + 32)[0] != 0x41B1:
        raise SystemExit("PT_LOAD#0 filesz 意外")

    so = DYNSYM_OFF + IDX * 24
    st_name, st_info, st_other, st_shndx, st_val, st_size = struct.unpack_from("<IBBHQQ", d, so)
    if st_name != 0x919:
        raise SystemExit(f"idx{IDX} st_name 意外: {st_name:#x}")
    old = d[NAME_FILE_OFF:].split(b"\x00")[0]
    print(f"idx{IDX} 原名 ({len(old)} 字节): {old[:60]!r}")

    nb, symoff, bsz, bshift = struct.unpack_from("<IIII", d, GH_OFF)
    if (nb, symoff, bsz) != (GH_NBUCKETS, GH_SYMOFF, GH_BLOOM_SIZE):
        raise SystemExit("gnu.hash 参数意外")
    chain_off = GH_OFF + 16 + 8 * bsz + 4 * nb
    ci = IDX - symoff
    cur_chain = struct.unpack_from("<I", d, chain_off + ci * 4)[0]
    print(f"chain[{ci}] 原值 {cur_chain:#010x}  (hash(原名)={gnu_hash(old):#010x})")

    # ---- 1. 改名 ----
    newname = b"gethostname\x00"
    d[NAME_FILE_OFF:NAME_FILE_OFF + len(newname)] = newname
    print(f".dynstr[{NAME_FILE_OFF:#x}] -> 'gethostname'")

    # ---- 2. dynsym ----
    struct.pack_into("<B", d, so + 4, 0x12)      # STB_GLOBAL | STT_FUNC
    struct.pack_into("<B", d, so + 5, 0)
    struct.pack_into("<H", d, so + 6, 11)        # .text
    struct.pack_into("<Q", d, so + 8, CODE)
    struct.pack_into("<Q", d, so + 16, 0x50)

    # ---- 3. chain ----
    h = gnu_hash(newname[:-1])
    newc = h & 0xFFFFFFFE                        # 保留原"非链尾"语义（原值 bit0=0）
    struct.pack_into("<I", d, chain_off + ci * 4, newc)
    print(f"chain[{ci}] -> {newc:#010x}")

    # ---- 4. bloom ----
    # glibc 的 bloom 检查要求两个 bit 同时为 1：
    #   hashbit1 = hash % 64
    #   hashbit2 = (hash >> l_gnu_shift) % 64    (l_gnu_shift == bloom_shift)
    bi = (h // 64) % bsz
    bit1 = h % 64
    bit2 = (h >> bshift) % 64
    bpos = GH_OFF + 16 + bi * 8
    bval = struct.unpack_from("<Q", d, bpos)[0]
    need = (1 << bit1) | (1 << bit2)
    if (bval & need) != need:
        bval |= need
        struct.pack_into("<Q", d, bpos, bval)
        print(f"bloom[{bi}] -> {bval:#018x} (置 bit {bit1} 和 bit {bit2})")
    else:
        print(f"bloom[{bi}] bit {bit1}/{bit2} 均已为 1")

    # ---- 5. 扩展 PT_LOAD#0 ----
    struct.pack_into("<Q", d, ph0 + 32, NEW_FILESZ)
    struct.pack_into("<Q", d, ph0 + 40, NEW_FILESZ)
    if any(b != 0 for b in d[0x41B1:NEW_FILESZ]):
        raise SystemExit("代码区非全 0")

    # ---- 6. 写代码 ----
    impl = build_impl(len(name))
    for va, w in impl:
        struct.pack_into("<I", d, va, w)
    d[FAKE_STR:FAKE_STR + 16] = fake + b"\x00" * (16 - len(fake))
    print(f"impl {CODE:#x}..{impl[-1][0]:#x} ({len(impl)} 条)")

    open(dst, "wb").write(d)
    print(f"写出 {dst} ({len(d)} 字节)")


if __name__ == "__main__":
    main()
