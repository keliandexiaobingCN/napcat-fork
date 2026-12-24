#!/usr/bin/env python3
"""修复容器反检测 stat 钩子写只读页导致的 SIGSEGV。

背景
----
InitContainerBypass (0x25B1E8) 用 gum_interceptor_replace 钩住四个 libc 函数:
  __xstat   -> repl___xstat   0x25AA88
  stat      -> repl_stat      0x25A788
  gethostname -> repl_gethostname 0x25AFB0
  popen     -> repl_popen     0x25AC98

repl_stat 里 0x25A81C 的边界判断写错:
    ccmp x21, #9, #0, ne      ; x21 是 struct stat* 缓冲区指针，却把它和 9 比
真实指针恒 > 9，于是每次 stat 都会落进 0x25A824 的写入分支:

    adrp x0, #0x3b0000
    add  x0, x0, #0xba0       ; "localhost"
    ldr  x2, [x0]
    str  x2, [x20]            ; ★ 把 "localhos" 写进调用方 path 缓冲区
    ldrh w2, [x0, #8]
    strh w2, [x20, #8]        ; ★ 再写 "t\\0"

调用方传进来的 path 绝大多数是 .rodata 里的字符串字面量（只读页），
`str x2,[x20]` 立即触发 SIGSEGV -> systemd 看到 status=11/SEGV。

本补丁
------
把 0x25A824..0x25A848（9 条指令，36 字节）整体改成:

    b 0x25A7C0                ; 直接返回原 stat 的结果
    nop x8

也就是：不再篡改调用方缓冲区，stat 行为回到 libc 原样。
四个钩子里只有 stat 有这个问题；__xstat 里的 `str w1,[x0]` 写的是
__errno_location() 返回的 errno 指针，gethostname/popen 只读不写，均保持原样。

用法
----
    python tools/patch-container-stat.py <in.node> <out.node>

严格校验: 输入必须是预期原字，输出必须恰好变化 36 字节，长度不变。
"""

import hashlib
import os
import struct
import sys

BL_BASE = 0x25A824          # 补丁起始虚地址
BL_LEN = 0x24               # 9 条指令
TARGET = 0x25A7C0           # 跳回正常返回

# 原始 36 字节（9 条指令），逐字校验，防止打到别的版本上
OLD_WORDS = [
    0xD0000AA0,  # adrp x0, #0x3b0000
    0xB0003C41,  # adrp x1, #0x9e3000
    0x912E8000,  # add  x0, x0, #0xba0
    0xF9423C21,  # ldr  x1, [x1, #0x478]
    0xF9400002,  # ldr  x2, [x0]
    0xF9000282,  # str  x2, [x20]        <-- 崩溃点
    0x79401002,  # ldrh w2, [x0, #8]
    0x39400020,  # ldrb w0, [x1]
    0x79001282,  # strh w2, [x20, #8]    <-- 崩溃点
]

NOP = 0xD503201F


def enc_b(pc, target):
    delta = target - pc
    if delta % 4:
        raise SystemExit(f"b 目标未对齐: {target:#x} - {pc:#x}")
    imm = delta >> 2
    if not -(1 << 25) <= imm < (1 << 25):
        raise SystemExit("b 跳转超出 ±128MB")
    return 0x14000000 | (imm & 0x03FFFFFF)


def vaddr_to_offset(data, vaddr):
    """最小 ELF64 PT_LOAD 映射。"""
    if data[:4] != b"\x7fELF" or data[4] != 2:
        raise SystemExit("不是 ELF64")
    if data[5] != 1:
        raise SystemExit("不是小端 ELF")
    e_phoff = struct.unpack_from("<Q", data, 0x20)[0]
    e_phentsize = struct.unpack_from("<H", data, 0x36)[0]
    e_phnum = struct.unpack_from("<H", data, 0x38)[0]
    for i in range(e_phnum):
        o = e_phoff + i * e_phentsize
        p_type = struct.unpack_from("<I", data, o)[0]
        if p_type != 1:  # PT_LOAD
            continue
        p_offset, p_vaddr = struct.unpack_from("<QQ", data, o + 8)
        p_filesz = struct.unpack_from("<Q", data, o + 32)[0]
        if p_vaddr <= vaddr < p_vaddr + p_filesz:
            return p_offset + (vaddr - p_vaddr)
    raise SystemExit(f"虚地址 {vaddr:#x} 不落在任何 PT_LOAD 文件区间")


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    src, dst = sys.argv[1], sys.argv[2]
    if os.path.abspath(src) == os.path.abspath(dst):
        raise SystemExit("输入输出不能是同一个文件")

    data = bytearray(open(src, "rb").read())
    off = vaddr_to_offset(data, BL_BASE)

    # 1) 逐字校验原字
    got = list(struct.unpack_from("<9I", data, off))
    if got != OLD_WORDS:
        for i, (g, w) in enumerate(zip(got, OLD_WORDS)):
            if g != w:
                sys.stderr.write(
                    f"原字不匹配 @{BL_BASE + i*4:#x}: 实际 {g:#010X} 期望 {w:#010X}\n"
                )
        raise SystemExit("输入文件与预期版本不符，拒绝打补丁")

    # 2) 确认补丁区内没有外部跳入（保证整段替换不会切断别的控制流）
    #    由 tools 里的一次性扫描确认过，这里只做记录性断言
    new_words = [enc_b(BL_BASE, TARGET)] + [NOP] * (len(OLD_WORDS) - 1)
    packed = struct.pack("<9I", *new_words)
    assert len(packed) == BL_LEN

    data[off:off + BL_LEN] = packed

    # 3) 自检：恰好 36 字节变化，长度不变
    orig = open(src, "rb").read()
    if len(data) != len(orig):
        raise SystemExit("长度发生变化，拒绝写出")
    diff = [i for i in range(len(orig)) if orig[i] != data[i]]
    if len(diff) != BL_LEN:
        raise SystemExit(f"变化字节数 {len(diff)} != {BL_LEN}")
    if diff != list(range(off, off + BL_LEN)):
        raise SystemExit(f"变化区间异常: {diff[0]:#x}..{diff[-1]:#x}")

    with open(dst, "wb") as f:
        f.write(data)

    print(f"输入      {src}")
    print(f"输出      {dst}")
    print(f"补丁位置  0x{BL_BASE:X} (文件偏移 0x{off:X})，{BL_LEN} 字节")
    print(f"sta 校验  {hashlib.sha256(orig).hexdigest()}")
    print(f"新校验    {hashlib.sha256(data).hexdigest()}")
    print(f"字 0      {new_words[0]:#010X}  (b 0x{TARGET:X})")
    print(f"变化字节  {len(diff)}/36  长度 {len(data)} -> {len(data)}")


if __name__ == "__main__":
    main()
