#!/usr/bin/env python3
"""patch-bypass-safety.py — 选择性禁用 DetectionBypass 里某些 Init*Bypass 组，
消除 Electron utilityProcess 里的 SIGSEGV（systemd status=11/SEGV，用户称"错误码11"）。

背景（符号表校准，非猜测）：
  ELF64 AArch64, napi2native.linux.arm64.node
  _ZN15DetectionBypassL16Hook_gethostnameEPcm   0x25A788 sz=0x300  安全(len 有检查)
  _ZN15DetectionBypassL10Hook_xstatEiPKcP4stat  0x25AA88 sz=0x110  拦截 __xstat64
  _ZN15DetectionBypassL9Hook_statEPKcP4stat     0x25AB98 sz=0x0FC  拦截 stat
  _ZN15DetectionBypassL11Hook_popenEPKcS1_      0x25AFB0 sz=0x234  伪造 tmpfile
  _ZN15DetectionBypassL10Hook_pcloseEP8_IO_FILE 0x25AC98 sz=0x314
  _ZN15DetectionBypassL10Hook_fopenEPKcS1_      0x25CD48 sz=0x2C4  maps 过滤(有界)
  _ZN15DetectionBypassL10Hook_fgetsEPciP8_IO_F.. 0x25D010 sz=0x388
  _ZN15DetectionBypassL11Hook_fcloseEP8_IO_FILE  0x25D398 sz=0x260
  _ZN15DetectionBypassL34Hook_NodeContextifyContextMetrics1EPPcmm 0x25B678 sz=0x1EC
      ^ strncpy/memset 会往调用方数组写 (0x25B7A8 / 0x25B7E4)

  _ZN15DetectionBypass19InitContainerBypassEv   0x25B1E8 sz=0x490
  _ZN15DetectionBypass16InitJsListBypassEv      0x25B878 sz=0xE7C
  _ZN15DetectionBypass20InitMapsFilterBypassEv  0x25D5F8 sz=0x4DC
      三个入口前 8 字节已用 4 种分支编码全 .text 扫描，覆盖安全。

已排除的假说（别再来一遍）：
  MapsLineContainsHiddenKeyword(0x25C9A0) 入口 0x25C9B4 是 `adrp x21, #0x9e3000`
  自己重装页基址，再用 `ldr x1, [x21, #0x668]` 取 TLS 块 —— 不依赖调用方传参，
  所以"fgets 把 x21=0x1000 当 TLS 基址"是误读，该函数本身安全。
  GetWrapperRange(0x246420) 的 0x2464E8 是与第一个 PT_LOAD 同余的 gum 调用，
  dlopen 修复（bl 0x265D70 = gum_process_find_module_by_name）就落在这里，正常。

实测结论：
  关掉 container + mapsfilter 两组后 utilityProcess 不再 SIGSEGV；
  js 组单独开启可长期稳定运行；window（CreateFakeQQWindow 假窗口）可用。

用法:
  python tools/patch-bypass-safety.py <in.node> <out.node> [group ...]

  group 省略 = container mapsfilter     (保留 js / window / process / hook)
  group 可选 = container js mapsfilter

  每组把对应 Init*Bypass 入口改成立即 `mov w0,#1; ret`，即"这组不装钩子"。
  EnableAllBypasses 里各组结果是 `and` 出来的，返回 1 等于"这组成功"，契约安全。
"""
import sys
import struct

# 组名 -> (入口地址, 期望原字1, 期望原字2)
GROUPS = {
    "container":  (0x25B1E8, 0xA9BC7BFD, 0x910003FD),   # InitContainerBypass
    "js":         (0x25B878, 0xA9AF7BFD, 0x90003C40),   # InitJsListBypass
    "mapsfilter": (0x25D5F8, 0xA9BB7BFD, 0x910003FD),   # InitMapsFilterBypass
}
DEFAULT_GROUPS = ["container", "mapsfilter"]
NEW_WORDS = [0x52800020, 0xD65F03C0]  # mov w0, #1 ; ret


class Elf:
    def __init__(self, data):
        self.d = data
        if data[:4] != b"\x7fELF" or data[4] != 2:
            raise SystemExit("不是 ELF64")
        if struct.unpack_from("<H", data, 0x12)[0] != 0xB7:
            raise SystemExit("不是 AARCH64")
        phoff = struct.unpack_from("<Q", data, 0x20)[0]
        phentsize = struct.unpack_from("<H", data, 0x36)[0]
        phnum = struct.unpack_from("<H", data, 0x38)[0]
        self.loads = []
        for i in range(phnum):
            o = phoff + i * phentsize
            p_type = struct.unpack_from("<I", data, o)[0]
            p_offset, p_vaddr = struct.unpack_from("<QQ", data, o + 8)
            p_filesz = struct.unpack_from("<Q", data, o + 32)[0]
            if p_type == 1:  # PT_LOAD
                self.loads.append((p_vaddr, p_offset, p_filesz))

    def v2o(self, va):
        for vaddr, off, filesz in self.loads:
            if vaddr <= va < vaddr + filesz:
                return off + (va - vaddr)
        raise SystemExit(f"虚拟地址 {va:#x} 不在任何 PT_LOAD 内")


def main():
    args = sys.argv[1:]
    if len(args) < 2:
        raise SystemExit(__doc__)
    src, dst = args[0], args[1]
    selected = args[2:] if len(args) > 2 else DEFAULT_GROUPS
    unknown = [g for g in selected if g not in GROUPS]
    if unknown:
        raise SystemExit(f"未知组 {unknown}，可选 {list(GROUPS)}")
    if not selected:
        raise SystemExit("至少选一组")

    with open(src, "rb") as f:
        old = f.read()
    data = bytearray(old)
    e = Elf(bytes(data))
    print(f"源 {src} ({len(old)} 字节)")
    print(f"禁用组: {', '.join(selected)}")

    patches = [(GROUPS[g][0], GROUPS[g][1], GROUPS[g][2], g) for g in selected]

    # 1) 逐字校验原字
    for va, w1, w2, name in patches:
        o = e.v2o(va)
        cur = list(struct.unpack_from("<II", data, o))
        if cur != [w1, w2]:
            raise SystemExit(
                f"{name} @{va:#x} 原字不符: 期望 "
                f"[{w1:#010x},{w2:#010x}] 实际 {[hex(x) for x in cur]}"
            )
        print(f"  {name:12s} @{va:#x} 原字 OK {[hex(x) for x in cur]}")

    # 2) 写入
    for va, _w1, _w2, name in patches:
        o = e.v2o(va)
        struct.pack_into("<II", data, o, *NEW_WORDS)

    if len(data) != len(old):
        raise SystemExit("长度变化，拒绝写出")

    # 3) 实际变化字节数
    changed = sum(1 for i in range(len(old)) if old[i] != data[i])

    with open(dst, "wb") as f:
        f.write(data)

    # 4) 复核
    e2 = Elf(bytes(data))
    print("复核:")
    ok_all = True
    for va, _a, _b, name in patches:
        o = e2.v2o(va)
        got = list(struct.unpack_from("<II", data, o))
        ok = got == NEW_WORDS
        ok_all = ok_all and ok
        print(f"  {name:12s} @{va:#x} = {[hex(x) for x in got]} {'OK' if ok else 'FAIL'}")

    # 未选中的组必须保持原样
    for g, (va, w1, w2) in GROUPS.items():
        if g in selected:
            continue
        o = e2.v2o(va)
        got = list(struct.unpack_from("<II", data, o))
        ok = got == [w1, w2]
        ok_all = ok_all and ok
        print(f"  {g:12s} @{va:#x} 未动 = {[hex(x) for x in got]} {'OK' if ok else 'FAIL'}")

    # dlopen 修复必须仍在
    o = e2.v2o(0x2464E8)
    w = struct.unpack_from("<I", data, o)[0]
    ok_all = ok_all and (w == 0x94007E22)
    print(f"  dlopen 修复 @0x2464e8 = {w:#010x} {'OK' if w == 0x94007E22 else 'FAIL'}")

    if not ok_all:
        raise SystemExit("复核失败")
    print(f"\n写出 {dst} ({len(data)} 字节, 变化 {changed} 字节)")


if __name__ == "__main__":
    main()
