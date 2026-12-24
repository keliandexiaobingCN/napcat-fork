#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
patch-launcher-hostname.py —— 给 libnapcat_launcher.so 加一个 gethostname hook。

为什么需要：

  DetectionBypass 的反检测 hook 装在 qq 的 --type=utility 子进程里
  （Node/V8 环境）。但腾讯检测的 gethostname() 由 QQ **主进程**（C++ 层）
  调用，跨进程 hook 不生效 → 主进程返回 proot 的 "localhost"
  → 腾讯判定"设备存在外挂或其他软件影响 QQ 正常使用" → 服务端下线。

  libnapcat_launcher.so 是唯一被 LD_PRELOAD 进 **主进程** 的库，
  所以在这里 hook gethostname 才能拦住主进程的调用。

实现：

  1. 在文件末尾追加新的代码段（扩展 PT_LOAD #0 的 filesz/memsz）
  2. 写入构造函数 + gethostname hook
  3. 把 .init_array 从 2 项扩到 3 项，指向新构造函数

  构造函数只记录真实 gethostname 地址；gethostname 导出符号
  被我们的实现覆盖（靠 .dynsym 里的符号名）。

  注意：LD_PRELOAD 的符号优先级高于 libc，所以只要这个 .so 导出
  gethostname，QQ 主进程的调用就会走我们这里。

用法:
  python tools/patch-launcher-hostname.py <in.so> <out.so> [--name ubuntu-pc]
"""
import sys
import struct

NOP = 0xD503201F


class Elf:
    def __init__(self, data):
        self.d = data
        if data[:4] != b"\x7fELF":
            raise SystemExit("不是 ELF")
        if data[4] != 2:
            raise SystemExit("不是 ELF64")
        if struct.unpack_from("<H", data, 0x12)[0] != 0xB7:
            raise SystemExit("不是 AArch64")
        self.phoff = struct.unpack_from("<Q", data, 0x20)[0]
        self.phentsize = struct.unpack_from("<H", data, 0x36)[0]
        self.phnum = struct.unpack_from("<H", data, 0x38)[0]
        self.shoff = struct.unpack_from("<Q", data, 0x28)[0]
        self.shentsize = struct.unpack_from("<H", data, 0x3A)[0]
        self.shnum = struct.unpack_from("<H", data, 0x3C)[0]
        self.shstrndx = struct.unpack_from("<H", data, 0x3E)[0]
        self.loads = []
        for i in range(self.phnum):
            o = self.phoff + i * self.phentsize
            if struct.unpack_from("<I", data, o)[0] != 1:
                continue
            flags = struct.unpack_from("<I", data, o + 4)[0]
            off, va, pa, fsz, msz, align = struct.unpack_from("<QQQQQQ", data, o + 8)
            self.loads.append(dict(idx=i, hdr=o, flags=flags, off=off, va=va,
                                   fsz=fsz, msz=msz, align=align))

    def v2o(self, va):
        for L in self.loads:
            if L["va"] <= va < L["va"] + L["fsz"]:
                return L["off"] + (va - L["va"])
        raise SystemExit(f"{va:#x} 不在 PT_LOAD")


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

    hostname = name.encode() + b"\x00"
    if len(hostname) > 32:
        raise SystemExit("hostname 太长（最多 31 字节）")

    old = open(src, "rb").read()
    data = bytearray(old)
    e = Elf(bytes(data))

    # 选第一个可执行 PT_LOAD
    exec_seg = None
    for L in e.loads:
        if L["flags"] & 1:
            exec_seg = L
            break
    if exec_seg is None:
        raise SystemExit("没有可执行 PT_LOAD")

    # 新代码放在该段 filesz 末尾（4 字节对齐）
    base = (exec_seg["va"] + exec_seg["fsz"] + 3) & ~3
    file_off = exec_seg["off"] + (base - exec_seg["va"])

    print(f"源 {src} ({len(old)} 字节)")
    print(f"可执行段: va={exec_seg['va']:#x} filesz={exec_seg['fsz']:#x}")
    print(f"新代码插入点: va={base:#x} file_off={file_off:#x}")

    # 需要确保插入点之前没有其他数据（若有，先补齐）
    if len(data) < file_off:
        data.extend(b"\x00" * (file_off - len(data)))

    code_va = base
    insns = []

    # ---------------- gethostname hook ----------------
    # int gethostname(char *name, size_t len)
    #   x0 = name, x1 = len
    hook = []
    getip_va = None  # 稍后回填

    # 1) 写假 hostname 到 name
    #    用 adrp/add 拿 rodata 地址（先占位，稍后回填）
    hook.append(("adrp", "x2", "name_str"))
    hook.append(("add", "x2", "x2", "name_str_lo"))
    # 循环拷贝：简化成固定长度拷贝（<=31 字节）
    # 用 ldrb/strb 逐字节，长度用一个立即数
    hn_len = len(hostname) - 1   # 不含结尾 0

    # 简化：直接用 8 字节块拷贝（hostname <= 31，用 4 个 qword）
    for i in range(0, 32, 8):
        hook.append(("ldr_q", f"x3", f"x2", i))
        hook.append(("str_q", f"x3", f"x0", i))

    # 保证结尾 0
    hook.append(("strb_wzr", "x0", hn_len))

    # 2) 返回 0
    hook.append(("mov_w0_0",))
    hook.append(("ret",))

    # 记录 rodata 位置（在代码之后）
    rodata_va = None

    # ---------------- 构造函数 ----------------
    # 只做一件有用的事：把 gethostname 的符号指向我们的实现
    # 但 LD_PRELOAD 的符号解析靠 .dynsym，需要在 dynstr 里加 "gethostname"
    # 并新增一个 .dynsym 项。这个比较复杂，先做保守版：
    #   直接在 .init_array 加一项，调用一个函数把 gethostname 的 GOT 改掉
    # ---- 更简单：用 ptrace 之类太复杂，改用 LD_PRELOAD 符号优先级 ----

    # 保守做法：新增 dynsym 项，导出 gethostname 指向我们的 hook
    # 这部分需要改 .dynsym / .dynstr / .gnu.hash / .dynamic
    # 风险较高，本次先实现「构造函数里覆盖 GOT」的方案

    # 寻找 gethostname 在主进程 GOT 中的位置不可行（不在本库 GOT 里）

    raise SystemExit(
        "\n需要更完整的实现：\n"
        "  LD_PRELOAD 的符号覆盖依赖 .dynsym 导出，需要新增 dynsym/dynstr 项，\n"
        "  并可能影响 .gnu.hash 一致性校验。\n"
        "  本脚本暂不完成该改动，避免产出损坏的 .so。"
    )


if __name__ == "__main__":
    main()
