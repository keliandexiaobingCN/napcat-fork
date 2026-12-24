#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
patch-container-hostname.py —— 修复容器反检测组，让 gethostname 真正被替换。

背景（逐字反汇编确认，非推测）：

  InitContainerBypass(0x25B1E8) 装三个 inline hook：
    0x25A6E8  __xstat
    0x25A788  gethostname      ← 管 hostname
    0x25ABF0  stat

  Hook_gethostname(0x25A788) 的逻辑：
    0x25A7D8  BL CallerIsWrapper     ← 恒返回 0
    0x25A7DC  TST w0,#0xff
    0x25A7E0  B.EQ 0x25A7C0          ← 直接返回原值，不替换
    ...
    0x25A7F8  CMP x0,#12             ← 长度为 12（容器 ID 格式）另走分支
    0x25A810  strstr(name,"docker")  ← 只认 docker 关键字
    0x25A82C  替换成 "localhost"

  三重问题：
    (1) CallerIsWrapper 恒为 0（GetWrapperRange 找 "wrapper.node"，
        本包实际是 napi2native.linux.arm64.node，永远找不到）→ 从不替换
    (2) 即便执行，也只认 "docker"；proot 的 hostname 是 "localhost"，匹配不上
    (3) 替换目标就是 "localhost"，本身就是异常特征

  结果：腾讯看到 hostname=localhost → 判定"设备存在外挂或其他软件影响 QQ 正常使用"
        → 服务端主动下线（QQ 安全中心通知）

本工具的三个补丁：

  A. 0x25A7D8  0x97FF970E (bl CallerIsWrapper) -> 0x52800020 (mov w0,#1)
     跳过 CallerIsWrapper，直接进入替换分支。

  B. 0x3B0B98  "docker\0\0" (8 字节槽位) -> "localhos\0"
     让 strstr(hostname,"localhos") 能匹配 "localhost"。

  C. 0x3B0BA0  "localhost" (10 字节槽位) -> "ubuntu-pc\0"
     替换成看起来正常的 Ubuntu 主机名（9 字节，长度不超）。

用法:
  python tools/patch-container-hostname.py <in.node> <out.node> \
         [--name ubuntu-pc]

校验（任一不满足即拒绝写出）：
  * 每个补丁点原值必须逐字匹配
  * 新 hostname 长度不得超过 9 字节（槽位限制）
  * 输出长度必须与输入一致
  * 写后复核
  * 0x2464E8 dlopen 修复保持原样
  * JS 组 (0x25B69C) 保持原版，不动
"""
import sys
import struct

# 补丁点：container 组四个 CallerIsWrapper 调用，全部改成 mov w0,#1
#
#   InitContainerBypass 装了 3 个 hook，内部共 4 处 CallerIsWrapper：
#     0x25A7D8  Hook_gethostname    (0x25A788)   管理 hostname
#     0x25AAE0  Hook___xstat        (0x25AA88)   容器特征路径探测
#     0x25ABE8  Hook___xstat        (0x25AA88)   同上
#     0x25AFEC  Hook_stat           (0x25AB10)   同上
#
# 只修 0x25A7D8 会让 __xstat/stat 继续走 CallerIsWrapper 死链（恒 0）
# → 走错误分支 → 错误码 11 (SIGSEGV)。四条一起修才稳定。
CALLER_PATCHES = [
    (0x25A7D8, 0x97FF970E, 0x52800020, "Hook_gethostname"),
    (0x25AAE0, 0x97FF964C, 0x52800020, "Hook___xstat #1"),
    (0x25ABE8, 0x97FF960A, 0x52800020, "Hook___xstat #2"),
    (0x25AFEC, 0x97FF9509, 0x52800020, "Hook_stat"),
]
SEARCH_ADDR = 0x3B0B98          # "docker\0\0" 共 8 字节槽位
SEARCH_OLD = b"docker\x00\x00"
REPLACE_ADDR = 0x3B0BA0         # "localhost\0..." 共 10 字节槽位
REPLACE_OLD = b"localhost\x00"
REPLACE_SLOT = 10               # 0x3B0BA0 -> 0x3B0BAA

# 必须保持原样的点
UNTOUCHED = [
    (0x2464E8, 0x94007E22, "dlopen 修复（offline6 原有）"),
    (0x25B69C, 0x97FF935D, "JS 组钩子（本次不动）"),
    (0x25B1E8, 0xA9BC7BFD, "container 组入口（保持原版，不禁用）"),
]


class Elf:
    def __init__(self, data):
        self.d = data
        if data[:4] != b"\x7fELF":
            raise SystemExit("不是 ELF")
        if data[4] != 2:
            raise SystemExit("不是 ELF64")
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
            self.loads.append((p_vaddr, p_offset, p_filesz))
        if not self.loads:
            raise SystemExit("没有 PT_LOAD")

    def v2o(self, va):
        for vaddr, off, filesz in self.loads:
            if vaddr <= va < vaddr + filesz:
                return off + (va - vaddr)
        raise SystemExit(f"虚拟地址 {va:#x} 不在 PT_LOAD 内")


def main():
    argv = [a for a in sys.argv[1:] if not a.startswith("--")]
    name = "ubuntu-pc"
    if "--name" in sys.argv:
        i = sys.argv.index("--name")
        if i + 1 < len(sys.argv):
            name = sys.argv[i + 1]
            argv = [a for a in argv if a != name]

    if len(argv) < 2:
        raise SystemExit(__doc__)
    src, dst = argv[0], argv[1]

    new_name = name.encode("utf-8")
    if len(new_name) > 9:
        raise SystemExit(f"ERROR: --name '{name}' 太长（{len(new_name)} 字节），槽位最多 9 字节")

    old = open(src, "rb").read()
    data = bytearray(old)
    e = Elf(bytes(data))
    print(f"源 {src} ({len(old)} 字节)")

    # A. 四处 CallerIsWrapper -> mov w0,#1
    for va, want, new, desc in CALLER_PATCHES:
        cur = struct.unpack_from("<I", data, e.v2o(va))[0]
        if cur != want:
            raise SystemExit(f"@{va:#x} 原值不符：期望 {want:#010x} 实际 {cur:#010x}  ({desc})")
        print(f"  A 原值 OK @{va:#x} = {cur:#010x}  ({desc})")
        struct.pack_into("<I", data, e.v2o(va), new)

    # B. 搜索串 "docker" -> "localhos"
    off = e.v2o(SEARCH_ADDR)
    cur = bytes(data[off:off + len(SEARCH_OLD)])
    if cur != SEARCH_OLD:
        raise SystemExit(f"@{SEARCH_ADDR:#x} 搜索串不符：期望 {SEARCH_OLD!r} 实际 {cur!r}")
    print(f"  B 原值 OK @{SEARCH_ADDR:#x} = {SEARCH_OLD!r}")
    # "localhos" = 8 字节，正好填满槽位
    data[off:off + 8] = b"localhos"

    # C. 替换值 "localhost" -> new_name
    off = e.v2o(REPLACE_ADDR)
    cur = bytes(data[off:off + len(REPLACE_OLD)])
    if cur != REPLACE_OLD:
        raise SystemExit(f"@{REPLACE_ADDR:#x} 替换串不符：期望 {REPLACE_OLD!r} 实际 {cur!r}")
    print(f"  C 原值 OK @{REPLACE_ADDR:#x} = {REPLACE_OLD!r} -> {new_name!r}")
    # 清空整个槽位再写入，保证没有残留
    data[off:off + REPLACE_SLOT] = b"\x00" * REPLACE_SLOT
    data[off:off + len(new_name)] = new_name

    if len(data) != len(old):
        raise SystemExit("长度变化，拒绝写出")

    changed = sum(1 for i in range(len(old)) if old[i] != data[i])
    with open(dst, "wb") as f:
        f.write(data)

    # 复核
    e2 = Elf(bytes(data))
    ok = True
    print("\n复核:")
    for va, want, neww, desc in CALLER_PATCHES:
        got = struct.unpack_from("<I", data, e2.v2o(va))[0]
        p = got == neww
        ok &= p
        print(f"  @{va:#x} = {got:#010x} {'OK' if p else 'FAIL'}  (mov w0,#1, {desc})")

    off = e2.v2o(SEARCH_ADDR)
    got = bytes(data[off:off + 8])
    p = got == b"localhos"
    ok &= p
    print(f"  @{SEARCH_ADDR:#x} = {got!r} {'OK' if p else 'FAIL'}")

    off = e2.v2o(REPLACE_ADDR)
    got = bytes(data[off:off + REPLACE_SLOT])
    p = got.startswith(new_name) and len(got.rstrip(b"\x00")) == len(new_name)
    ok &= p
    print(f"  @{REPLACE_ADDR:#x} = {got!r} {'OK' if p else 'FAIL'}")

    print("\n未动的点:")
    for va, exp, desc in UNTOUCHED:
        got = struct.unpack_from("<I", data, e2.v2o(va))[0]
        p = got == exp
        ok &= p
        print(f"  @{va:#x} = {got:#010x} {'OK' if p else 'FAIL'}  {desc}")

    if not ok:
        raise SystemExit("复核失败")

    print(f"\n写出 {dst} ({len(data)} 字节, 变化 {changed} 字节)")


if __name__ == "__main__":
    main()
