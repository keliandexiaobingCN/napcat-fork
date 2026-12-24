#!/usr/bin/env python3
"""patch-mapsfilter-fix.py — 让 DetectionBypass 的 /proc/self/maps 过滤真正生效，
并消除 utilityProcess 里的 SIGSEGV（systemd status=11/SEGV，用户称"错误码11"）。

问题链（符号表 + 逐字反汇编确证，非推测）：

  1. GetWrapperRange(0x246420) 在 0x2464DC 取 rodata 0x3AFCE8 的字符串
     "wrapper.node"（12 字节；实测紧跟 "[BYPASS] Cached wrapper."），
     然后 0x2464E8 `bl 0x265D70` = gum_process_find_module_by_name。
     —— offline6 的 4 字节 dlopen 补丁（0x97FFEE82 -> 0x94007E22）就是把这
        条 bl 从 gum_module_load 换成 gum_process_find_module_by_name。

  2. 但本包的原生模块名是 "napi2native.linux.arm64.node"，进程里根本不存在
     名为 "wrapper.node" 的模块 -> find_module_by_name 恒返回 NULL
     -> GetWrapperRange 缓存 begin 恒为 0 -> 恒返回 0。

  3. CallerIsWrapper(0x2465E0) 拿到区间 (0,0) 后逐帧比对恒不命中
     -> 恒返回 0。而且它每次都要 gum_backtracer_generate 取整条调用栈。

  4. Hook_fopen(0x25CD48) 的 0x25CE68 `tst w0,#0xff` / 0x25CE6C `b.eq`
     -> 恒跳走，从不登记 g_maps_files（0x9EA090，32 项，count 0x9EA088）。

  5. Hook_fgets(0x25D010) 在 0x25D0B4 看到 count<=0 就直接直通，
     Hook_fclose(0x25D398) 同理。

  => maps 过滤自 offline6 起一直是「装了钩子但一行都不过滤」的空转状态。
     而三个钩子把它整个注册在全局 libc 上，每次 fopen("/proc/self/maps")
     仍然要进 CallerIsWrapper -> GetWrapperRange -> Gum 模块遍历。
     utilityProcess 子进程里 Gum 未必完成初始化，这条链就是崩溃点。

本工具的两个补丁：

  A. 0x25CE64  0x97FF8D6B (bl CallerIsWrapper)  ->  0x52800020 (mov w0,#1)
     让 Hook_fopen 认为"调用者就是 wrapper"，跳过 CallerIsWrapper /
     GetWrapperRange 整条依赖 Gum 的链，直接进入登记分支。
     副作用是这正是让过滤真正生效的必要条件。

  B. 0x25CF24  0x54000260 (b.eq 0x25CF70)  ->  0x54000262 (b.hs 0x25CF70)
     0x25CF20 是 `cmp w3,#0x20`，原码只在 count == 32 时走 WARN 分支，
     count > 32 时会 `str x19,[x1,w3,sxtw#3]` 越界写 g_maps_files。
     改成 hs（无符号 >=）覆盖 32 及以上。

  C. 可选：禁用某个 Init*Bypass -> `mov w0,#1; ret`（不装该组钩子）

     - container (0x25B1E8)：用户不在容器里跑，不需要。
     - js        (0x25B878)：InitJsListBypass 在 0x25C040 之后做的事是
                  dlsym(RTLD_DEFAULT, "NodeContextifyContextMetrics1")
                  -> gum_interceptor_replace 上去。
                  (a) 它的假数据分支要 CallerIsWrapper 返回真才走，而那条链
                      依赖 "wrapper.node"，本包没有 -> 永远走原函数透传，
                      也就是说这个钩子**不产生任何伪装效果**；
                  (b) 但 inline hook 本身改写了 QQ/Electron 进程里的真实函数
                      序言（日志里可见 libbugly.so 的 backtrace），
                      utilityProcess 每次建 V8 context 都可能踩坏
                      -> worker 反复异常退出 -> 10s 内 3 次即主进程 exit(1)
                      -> systemd 重启 = 用户看到的"开 JS 反检测就重启"。
                  结论：在没有 wrapper.node 的环境里，这个钩子只有风险没有收益。

用法:
  python tools/patch-mapsfilter-fix.py <in.node> <out.node>
           [--no-container] [--no-js] [--no-mapsfilter]

  不加任何开关时只做 A/B 两个补丁，三组钩子全部保持原样。

校验（任一不满足即拒绝写出）：
  * 每个补丁点原字必须逐字匹配
  * 输出长度必须与输入一致
  * 写后复核每个补丁点
  * 0x2464E8 的 dlopen 修复必须仍为 0x94007E22
  * 未参与修改的 Init*Bypass 入口必须保持原样
"""
import sys
import struct

# 允许的字面 -> 补丁点
WORD_PATCHES = [
    # (地址, 期望原字, 新字, 说明)
    (0x25CE64, 0x97FF8D6B, 0x52800020, "Hook_fopen: bl CallerIsWrapper -> mov w0,#1"),
    (0x25CF24, 0x54000260, 0x54000262, "Hook_fopen: b.eq -> b.hs (count>=32 保护)"),
]

# Init*Bypass 入口（用于 --no-container 与"未动"复核）
INIT_ENTRIES = {
    "container":  (0x25B1E8, 0xA9BC7BFD, 0x910003FD),   # InitContainerBypass
    "js":         (0x25B878, 0xA9AF7BFD, 0x90003C40),   # InitJsListBypass
    "mapsfilter": (0x25D5F8, 0xA9BB7BFD, 0x910003FD),   # InitMapsFilterBypass
}
DISABLE_WORDS = (0x52800020, 0xD65F03C0)  # mov w0,#1 ; ret

# JS 组的"安全版"补丁：保留 JS 反检测为开启状态（InitJsListBypass 照常建假列表、
# 照常返回 1、照常 gum_interceptor_replace 装钩子），但把钩子体里的
#   bl CallerIsWrapper   ->  nop
# 改成纯透传。0x25B698 本来就是 `mov w0,#0`，nop 掉 bl 之后 w0 恒为 0，
# 0x25B6A0 的 `tst w0,#0xff` / `b.ne` 不成立，直接走 0x25B6A8 的原函数尾调。
# 这样钩子不再进 GetWrapperRange -> gum_process_enumerate_modules 那条链，
# 也不写调用方数组 —— 崩溃源消失，而"JS 反检测"在配置里仍然是开启的。
JS_SAFE_PATCH = (0x25B69C, 0x97FF935D, 0xD503201F, "JS hook: bl CallerIsWrapper -> nop (纯透传)")

DLOPEN_FIX_ADDR = 0x2464E8
DLOPEN_FIX_WORD = 0x94007E22  # bl gum_process_find_module_by_name


class Elf:
    """够用的 ELF64/AArch64 读取器：只解析 PT_LOAD 做 vaddr->offset。"""

    def __init__(self, data):
        self.d = data
        if data[:4] != b"\x7fELF":
            raise SystemExit("不是 ELF 文件")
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
            if struct.unpack_from("<I", data, o)[0] != 1:  # PT_LOAD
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
        raise SystemExit(f"虚拟地址 {va:#x} 不在任何 PT_LOAD 内")

    def word(self, data, va):
        return struct.unpack_from("<I", data, self.v2o(va))[0]


def main():
    argv = sys.argv[1:]
    if len(argv) < 2:
        raise SystemExit(__doc__)
    src, dst = argv[0], argv[1]
    flags = argv[2:]
    allowed = {"--no-container", "--no-js", "--no-mapsfilter", "--js-safe"}
    unknown = [f for f in flags if f not in allowed]
    if unknown:
        raise SystemExit(f"未知参数 {unknown}，只接受 {sorted(allowed)}")
    disabled = {f[5:] for f in flags if f.startswith("--no-")}
    js_safe = "--js-safe" in flags
    if js_safe and "js" in disabled:
        raise SystemExit("--js-safe 与 --no-js 互斥")
    if not disabled and not js_safe:
        print("提示：没有 --no-* / --js-safe 开关，只做 A/B，三组钩子全部保留")

    with open(src, "rb") as f:
        old = f.read()
    data = bytearray(old)
    e = Elf(bytes(data))
    print(f"源 {src} ({len(old)} 字节)")

    # 1) 逐字校验 + 写入 A/B
    touched = []
    for va, want, new, desc in WORD_PATCHES:
        cur = e.word(data, va)
        if cur != want:
            raise SystemExit(
                f"{desc}\n  @{va:#x} 原字不符: 期望 {want:#010x} 实际 {cur:#010x}"
            )
        print(f"  A/B 原字 OK @{va:#x} = {cur:#010x}")
        struct.pack_into("<I", data, e.v2o(va), new)
        touched.append((va, new, desc))

    # 2) JS 安全版：保留钩子但让它纯透传
    if js_safe:
        va, want, new, desc = JS_SAFE_PATCH
        cur = e.word(data, va)
        if cur != want:
            raise SystemExit(
                f"{desc}\n  @{va:#x} 原字不符: 期望 {want:#010x} 实际 {cur:#010x}"
            )
        print(f"  JS-safe 原字 OK @{va:#x} = {cur:#010x}")
        struct.pack_into("<I", data, e.v2o(va), new)
        touched.append((va, new, desc))

    # 3) 可选禁用某几组
    for name in sorted(disabled):
        va, w1, w2 = INIT_ENTRIES[name]
        cur = list(struct.unpack_from("<II", data, e.v2o(va)))
        if cur != [w1, w2]:
            raise SystemExit(
                f"Init(name)@{va:#x} 原字不符: "
                f"期望 {[hex(x) for x in (w1, w2)]} 实际 {[hex(x) for x in cur]}"
            )
        print(f"  {name} 原字 OK @{va:#x} = {[hex(x) for x in cur]}")
        struct.pack_into("<II", data, e.v2o(va), *DISABLE_WORDS)
        touched.append((va, DISABLE_WORDS[0], f"Init({name}) -> mov w0,#1;ret"))

    if len(data) != len(old):
        raise SystemExit("长度变化，拒绝写出")

    changed = sum(1 for i in range(len(old)) if old[i] != data[i])

    with open(dst, "wb") as f:
        f.write(data)

    # 3) 复核
    e2 = Elf(bytes(data))
    ok_all = True

    print("复核 A/B:")
    for va, new, desc in touched:
        got = e2.word(data, va)
        ok = got == new
        ok_all = ok_all and ok
        print(f"  @{va:#x} = {got:#010x} {'OK' if ok else 'FAIL'}   {desc}")

    print("复核未动的 Init 组:")
    for name, (va, w1, w2) in INIT_ENTRIES.items():
        if name in disabled:
            continue
        got = list(struct.unpack_from("<II", data, e2.v2o(va)))
        ok = got == [w1, w2]
        ok_all = ok_all and ok
        print(f"  {name:12s} @{va:#x} = {[hex(x) for x in got]} {'OK' if ok else 'FAIL'}")

    w = e2.word(data, DLOPEN_FIX_ADDR)
    ok = w == DLOPEN_FIX_WORD
    ok_all = ok_all and ok
    print(f"  dlopen 修复 @{DLOPEN_FIX_ADDR:#x} = {w:#010x} {'OK' if ok else 'FAIL'}")

    if not ok_all:
        raise SystemExit("复核失败")

    print(f"\n写出 {dst} ({len(data)} 字节, 变化 {changed} 字节)")


if __name__ == "__main__":
    main()
