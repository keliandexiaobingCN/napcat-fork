#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
patch-container-trigger.py —— 让 EnableAllBypasses 真正调用 InitContainerBypass。

背景（符号表 + 控制流逐条确认）：

  DetectionBypass::EnableAllBypasses(bool x6) @0x25E0E8
  按参数分别调用：
    0x25E158  CBNZ w26 → 0x25E214   InitWindowBypass
    0x25E15C  CBNZ w25 → 0x25E204   InitMapsFilterBypass
    0x25E160  CBNZ w24 → 0x25E1F4   InitCmdlineBypass
    0x25E164  CBNZ w23 → 0x25E1DC   (BL 0x241970 后进 InitJsListBypass)
    0x25E168  CBNZ w22 → 0x25E1E8   InitJsListBypass

  **没有 InitContainerBypass（0x25B1E8）的调用点。**
  用符号表全盘扫描确认：0x25B1E8 在整个二进制里没有任何 BL 指向它。
  这是 NapCat 原版的缺陷：container 组配置项、代码、gethostname/stat/popen
  钩子全部写好，但启用的入口漏了 → hostname 永远是 proot 的 localhost
  → 腾讯判定"设备存在外挂或其他软件影响 QQ 正常使用"。

本工具的两个补丁：

  A. 0x25E220  0x17FFFFF9 (b 0x25E204) -> 0x1400000B (b 0x2CA388)
     主流程末尾改跳到跳板。

  B. 0x2CA388  NOP 填充区写入跳板：
        stp  x29, x30, [sp, #-16]!
        bl   0x25B1E8            ; InitContainerBypass
        ldp  x29, x30, [sp], #16
        b    0x25E204            ; 回到原目标
     该区域位于第一个 PT_LOAD（flags=0x5, X-R），是 14 个 NOP 的孤立填充，
     前后都不会被执行到。

用法:
  python tools/patch-container-trigger.py <in.node> <out.node>
"""
import sys
import struct

# A. 主流程改跳
HOOK_SITE = 0x25E220
HOOK_OLD = 0x17FFFFF9      # b 0x25E204
HOOK_NEW = 0x1400000B      # b 0x2CA388
ORIG_TARGET = 0x25E204

# B. 跳板
TRAMPOLINE = 0x2CA388
TRAMPOLINE_SIZE = 20       # 5 条指令
NOP = 0xD503201F
INIT_CONTAINER = 0x25B1E8


def enc_stp_pre(wt, rt2, rn, imm7):
    """stp wt, rt2, [rn, #imm7]!"""
    return (0x29800000 | ((imm7 & 0x7F) << 15) | (rt2 << 10) | (rn << 5) | wt)


def enc_ldp_post(wt, rt2, rn, imm7):
    """ldp wt, rt2, [rn], #imm7"""
    return (0x28C00000 | ((imm7 & 0x7F) << 15) | (rt2 << 10) | (rn << 5) | wt)


def enc_bl(addr, target):
    off = (target - addr) >> 2
    if not (-0x2000000 <= off < 0x2000000):
        raise SystemExit(f"BL 超出范围: {addr:#x} -> {target:#x}")
    return 0x94000000 | (off & 0x03FFFFFF)


def enc_b(addr, target):
    off = (target - addr) >> 2
    if not (-0x2000000 <= off < 0x2000000):
        raise SystemExit(f"B 超出范围: {addr:#x} -> {target:#x}")
    return 0x14000000 | (off & 0x03FFFFFF)


class Elf:
    def __init__(self, data):
        self.d = data
        if data[:4] != b"\x7fELF":
            raise SystemExit("不是 ELF")
        if struct.unpack_from("<H", data, 0x12)[0] != 0xB7:
            raise SystemExit("不是 AArch64")
        phoff = struct.unpack_from("<Q", data, 0x20)[0]
        phentsize = struct.unpack_from("<H", data, 0x36)[0]
        phnum = struct.unpack_from("<H", data, 0x38)[0]
        self.loads = []
        for i in range(phnum):
            o = phoff + i * phentsize
            if struct.unpack_from("<I", data, o)[0] != 1:
                continue
            p_offset, p_vaddr = struct.unpack_from("<QQ", data, o + 8)
            p_filesz = struct.unpack_from("<Q", data, o + 32)[0]
            p_flags = struct.unpack_from("<I", data, o + 4)[0]
            self.loads.append((p_vaddr, p_offset, p_filesz, p_flags))
        if not self.loads:
            raise SystemExit("没有 PT_LOAD")

    def v2o(self, va):
        for vaddr, off, filesz, flags in self.loads:
            if vaddr <= va < vaddr + filesz:
                return off + (va - vaddr)
        raise SystemExit(f"{va:#x} 不在 PT_LOAD 内")

    def flags_of(self, va):
        for vaddr, off, filesz, flags in self.loads:
            if vaddr <= va < vaddr + filesz:
                return flags
        return 0


def main():
    argv = [a for a in sys.argv[1:]]
    if len(argv) < 2:
        raise SystemExit(__doc__)
    src, dst = argv[0], argv[1]

    old = open(src, "rb").read()
    data = bytearray(old)
    e = Elf(bytes(data))
    print(f"源 {src} ({len(old)} 字节)")

    # 检查跳板区在可执行段
    fl = e.flags_of(TRAMPOLINE)
    if not (fl & 0x1):
        raise SystemExit(f"跳板 {TRAMPOLINE:#x} 所在段不可执行（flags={fl:#x}）")
    print(f"  跳板段 flags={fl:#x} (含 X) OK")

    # A. 改主流程跳转
    off = e.v2o(HOOK_SITE)
    cur = struct.unpack_from("<I", data, off)[0]
    if cur != HOOK_OLD:
        raise SystemExit(f"@{HOOK_SITE:#x} 原值不符：期望 {HOOK_OLD:#010x} 实际 {cur:#010x}")
    print(f"  A 原值 OK @{HOOK_SITE:#x} = {cur:#010x} (b {ORIG_TARGET:#x})")
    struct.pack_into("<I", data, off, HOOK_NEW)

    # B. 写跳板
    toff = e.v2o(TRAMPOLINE)
    # 确认原内容是 NOP
    for i in range(TRAMPOLINE_SIZE // 4):
        w = struct.unpack_from("<I", data, toff + i * 4)[0]
        if w != NOP:
            raise SystemExit(f"跳板 @{TRAMPOLINE + i*4:#x} 不是 NOP：{w:#010x}")
    print(f"  B 跳板区 {TRAMPOLINE:#x} 确认是 NOP 填充")

    code = [
        enc_stp_pre(29, 30, 31, -2),                    # stp x29,x30,[sp,#-16]!
        enc_bl(TRAMPOLINE + 4, INIT_CONTAINER),         # bl InitContainerBypass
        enc_ldp_post(29, 30, 31, 2),                    # ldp x29,x30,[sp],#16
        enc_b(TRAMPOLINE + 12, ORIG_TARGET),            # b 0x25E204
        NOP,                                            # 填充
    ]
    for i, w in enumerate(code):
        struct.pack_into("<I", data, toff + i * 4, w)

    if len(data) != len(old):
        raise SystemExit("长度变化，拒绝写出")

    changed = sum(1 for i in range(len(old)) if old[i] != data[i])
    with open(dst, "wb") as f:
        f.write(data)

    # 复核
    e2 = Elf(bytes(data))
    ok = True
    print("\n复核:")
    got = struct.unpack_from("<I", data, e2.v2o(HOOK_SITE))[0]
    p = got == HOOK_NEW
    ok &= p
    print(f"  @{HOOK_SITE:#x} = {got:#010x} {'OK' if p else 'FAIL'}  (b {TRAMPOLINE:#x})")

    print("  跳板:")
    toff = e2.v2o(TRAMPOLINE)
    for i in range(4):
        w = struct.unpack_from("<I", data, toff + i * 4)[0]
        print(f"    @{TRAMPOLINE + i*4:#x} = {w:#010x}")

    # 验证 BL 目标
    blw = struct.unpack_from("<I", data, toff + 4)[0]
    imm = blw & 0x03FFFFFF
    if imm & 0x02000000:
        imm -= 0x04000000
    tgt = (TRAMPOLINE + 4) + imm * 4
    p = tgt == INIT_CONTAINER
    ok &= p
    print(f"    BL 目标 = {tgt:#x} {'OK (InitContainerBypass)' if p else 'FAIL'}")

    if not ok:
        raise SystemExit("复核失败")

    print(f"\n写出 {dst} ({len(data)} 字节, 变化 {changed} 字节)")


if __name__ == "__main__":
    main()
