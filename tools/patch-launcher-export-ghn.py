#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
patch-launcher-export-ghn.py —— 让 libnapcat_launcher.so 导出 gethostname。

思路（零内存 patch，零 mprotect，零崩溃风险）：

  libnapcat_launcher.so 已经在 QQ 主进程的 LD_PRELOAD 里，而且它自己就在用
  符号覆盖技术（导出了 fopen64 / open64 来拦截 QQ 的调用）。只要它再导出一个
  gethostname，动态链接器就会把主进程对 gethostname 的调用绑定到我们这里，
  优先于 libc。

  之前用 inline hook（mprotect + 写 libc 代码页）失败并导致 QQ 起不来，
  因为 mprotect(PROT_READ|PROT_WRITE) 会让整页 libc 临时不可执行，
  并发执行该页的线程直接 SIGSEGV。本方案完全规避这一点。

难点与解法：

  要加导出符号就得让 .gnu.hash 能找到它。gnu.hash 要求同一 bucket 的符号
  索引连续，而：

      TARGET_PACKAGE_JSON_ALT (idx 80)  hash%17 = 13  → bucket 13 区间 [80,81]
      gethostname                      hash%17 = 4   → 应在 bucket 4 区间 [63,65]

  索引 80 无法插进 bucket 4 的区间。所以改用经典 sysv hash：

  1. 复用 idx 80 槽位：.dynstr 里把 "TARGET_PACKAGE_JSON_ALT" 覆盖成
     "gethostname"，dynsym[80] 改成 FUNC/GLOBAL 指向我们的实现
  2. 构造 nbucket=1 的 sysv hash 表（所有符号串成一条链）
  3. .dynamic 里把 DT_GNU_HASH 标签改成 DT_HASH，指向新表
     → ld.so 改用 sysv hash，任何名字都能逐个 strcmp 找到

  其余 82 个符号仍可正常解析（nbucket=1 时遍历全表，慢但正确）。

用法:
  python tools/patch-launcher-export-ghn.py <in.so> <out.so> [--name ubuntu-pc]
"""
import sys
import struct

# .text 内空隙（0x41b1 之后是纯 0 填充）
CODE = 0x4200
FAKE_STR = 0x4380
NEW_TEXT_FILESZ = 0x4400

# 复用 idx 80 的槽位
REUSE_IDX = 68        # _ZSt23__is_constant_evaluatedv (无重定位、极少外部引用)
OLD_NAME_OFF = 0x55          # .dynstr 内偏移（0xa98 + 0x55 = 0xaed）
OLD_NAME_LEN = 31            # 原名字 30 字节 + null

DYNSTR_OFF = 0xA98
DYNSYM_OFF = 0x2D0
DYNSYM_N = 83
DYNAMIC_OFF = 0xFDA0

HASH_FILE_OFF = 0x12600      # 文件末尾空隙
HASH_SIZE = 4 + 4 + 4 * 1 + 4 * DYNSYM_N


def stp_const(*_):
    pass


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


def build_impl(name_len):
    """int gethostname(char *name, size_t len)"""
    ins = []
    pc = CODE

    def emit(w):
        nonlocal pc
        ins.append((pc, w))
        pc += 4

    fails = []
    c = len(ins); emit(0); fails.append((c, 1))
    c = len(ins); emit(0); fails.append((c, 0))

    emit(adr(2, pc, FAKE_STR))
    emit(movz(3, name_len))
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

    for idx, reg in fails:
        va = ins[idx][0]
        ins[idx] = (va, cbz(reg, va, fail))
    return ins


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
        raise SystemExit("hostname 太长（<=15）")

    d = bytearray(open(src, "rb").read())

    # ---- 0. 前置校验 ----
    phoff = struct.unpack_from("<Q", d, 0x20)[0]
    phentsize = struct.unpack_from("<H", d, 0x36)[0]
    phnum = struct.unpack_from("<H", d, 0x38)[0]
    loads = []
    for i in range(phnum):
        o = phoff + i * phentsize
        if struct.unpack_from("<I", d, o)[0] == 1:
            loads.append(o)
    if len(loads) < 2:
        raise SystemExit("PT_LOAD 不足")
    ph0, ph1 = loads[0], loads[1]

    if struct.unpack_from("<Q", d, ph0 + 32)[0] != 0x41B1:
        raise SystemExit("PT_LOAD#0 filesz 意外")

    old_name = d[DYNSTR_OFF + OLD_NAME_OFF:].split(b"\x00")[0]
    if old_name != b"_ZSt23__is_constant_evaluatedv":
        raise SystemExit(f"idx68 名字意外: {old_name!r}")

    # ---- 1. 扩展 PT_LOAD#0，写 impl ----
    struct.pack_into("<Q", d, ph0 + 32, NEW_TEXT_FILESZ)
    struct.pack_into("<Q", d, ph0 + 40, NEW_TEXT_FILESZ)
    if any(b != 0 for b in d[0x41B1:NEW_TEXT_FILESZ]):
        raise SystemExit("代码区非全 0")

    impl = build_impl(len(name))
    for va, w in impl:
        struct.pack_into("<I", d, va, w)
    print(f"impl {CODE:#x}..{impl[-1][0]:#x} ({len(impl)} 条)")

    d[FAKE_STR:FAKE_STR + 16] = fake + b"\x00" * (16 - len(fake))

    # ---- 2. 覆盖 dynstr 里的名字 ----
    doff = DYNSTR_OFF + OLD_NAME_OFF
    d[doff:doff + 24] = b"gethostname\x00" + b"\x00" * 12
    print(f".dynstr[{doff:#x}] -> 'gethostname'")

    # ---- 3. 改 dynsym[80] ----
    so = DYNSYM_OFF + REUSE_IDX * 24
    st_name = struct.unpack_from("<I", d, so)[0]
    struct.pack_into("<I", d, so, st_name)                    # 名字偏移不变
    struct.pack_into("<B", d, so + 4, 0x12)                   # FUNC | GLOBAL
    struct.pack_into("<B", d, so + 5, 0)                      # visibility
    struct.pack_into("<H", d, so + 6, 11)                     # .text
    struct.pack_into("<Q", d, so + 8, CODE)                   # st_value
    struct.pack_into("<Q", d, so + 16, len(impl) * 4)         # st_size
    print(f"dynsym[{REUSE_IDX}] -> FUNC @ {CODE:#x}")

    # ---- 4. 扩展 PT_LOAD#1 以容纳 hash 表 ----
    p1_off = struct.unpack_from("<Q", d, ph1 + 8)[0]
    p1_va = struct.unpack_from("<Q", d, ph1 + 16)[0]
    need_filesz = (HASH_FILE_OFF + HASH_SIZE) - p1_off
    cur_filesz = struct.unpack_from("<Q", d, ph1 + 32)[0]
    cur_memsz = struct.unpack_from("<Q", d, ph1 + 40)[0]
    # bss 区间（filesz..memsz 之间）原本由 ld.so 清零；一旦扩展 filesz，
    # 这段会变成文件内容（.comment 的 GCC 字符串），污染 .bss 里的全局变量。
    # 先把对应文件字节清零，恢复 bss 语义。
    bss_f = p1_off + cur_filesz
    bss_e = p1_off + cur_memsz
    if bss_e > bss_f:
        d[bss_f:bss_e] = bytes(bss_e - bss_f)
        print(f"清零 bss 文件区 {bss_f:#x}..{bss_e:#x} (va {p1_va+cur_filesz:#x}..{p1_va+cur_memsz:#x})")
    if need_filesz > cur_filesz:
        struct.pack_into("<Q", d, ph1 + 32, need_filesz)
        struct.pack_into("<Q", d, ph1 + 40, need_filesz)
        print(f"PT_LOAD#1 filesz {cur_filesz:#x} -> {need_filesz:#x}")
    hash_va = p1_va + (HASH_FILE_OFF - p1_off)

    if len(d) < HASH_FILE_OFF + HASH_SIZE:
        raise SystemExit("文件太短，放不下 hash 表")
    if any(b != 0 for b in d[HASH_FILE_OFF:HASH_FILE_OFF + HASH_SIZE]):
        # 文件末尾空隙应为 0；非 0 也允许（会覆盖调试信息）
        pass

    # ---- 5. 构造 sysv hash 表（nbucket=1）----
    nbucket = 1
    nchain = DYNSYM_N
    tbl = bytearray()
    tbl += struct.pack("<II", nbucket, nchain)
    tbl += struct.pack("<I", 1)                      # bucket[0] = 符号 1 起点
    chain = [0] * nchain
    for i in range(1, nchain - 1):
        chain[i] = i + 1
    chain[nchain - 1] = 0                            # 末项结束
    for c in chain:
        tbl += struct.pack("<I", c)
    assert len(tbl) == HASH_SIZE, (len(tbl), HASH_SIZE)
    d[HASH_FILE_OFF:HASH_FILE_OFF + HASH_SIZE] = tbl
    print(f"sysv hash 表 @file {HASH_FILE_OFF:#x} / va {hash_va:#x}")

    # ---- 6. .dynamic: DT_GNU_HASH -> DT_HASH ----
    o = DYNAMIC_OFF
    found = False
    while o < DYNAMIC_OFF + 0x1F0:
        tag, val = struct.unpack_from("<Qq", d, o)
        if tag == 0:
            break
        if tag == 0x6FFFFEF5:                        # DT_GNU_HASH
            struct.pack_into("<Q", d, o, 4)          # DT_HASH (tag=4! 5 是 DT_STRTAB)
            struct.pack_into("<q", d, o + 8, hash_va)
            found = True
            print(f".dynamic@{o:#x}: DT_GNU_HASH -> DT_HASH(tag=4) = {hash_va:#x}")
            break
        o += 16
    if not found:
        raise SystemExit("找不到 DT_GNU_HASH")

    open(dst, "wb").write(d)
    print(f"写出 {dst} ({len(d)} 字节)")


if __name__ == "__main__":
    main()
