#!/usr/bin/env python3
"""两阶段 enableAllBypasses 补丁（同步预热，不依赖计时）。

根因（反汇编确认，目标 napi2native.linux.arm64.node）:
  CallerIsWrapper @0x2465E0 需要 wrapper 模块地址区间，由 GetWrapperRange
  @0x246420 惰性初始化:
    0x246494  pthread_mutex_lock(s_mutex @0x9E9A88)        <- 非递归锁
    0x2464E8  bl gum_module_load("wrapper.node" @0x3AFCE8) <- dlopen，内部 stat/open/fopen
    0x246574  strb w1,[x0,#24]                             <- s_initialized(@0x9E9A80)=1
  s_initialized 写在 dlopen 之后，因此 dlopen 期间触发的 I/O 若命中已安装的 hook，
  会重入 CallerIsWrapper -> GetWrapperRange -> 再锁同一把非递归锁 -> 自死锁。

  有 TPIDR 重入守卫的只有 5 个:
    Hook_openat 0x259B30 / Hook_read 0x2598C8 / Hook_fopen 0x25CD48
    Hook_fgets 0x25D010 / Hook_fclose 0x25D398
  没有守卫的:
    Hook_stat 0x25AB98 / Hook_xstat 0x25AA88 / Hook_popen 0x25AFB0
    Hook_pclose 0x25AC98 / Hook_gethostname 0x25A788
    Hook_NodeContextifyContextMetrics1 0x25B678
  另外 Hook_fopen 自身也在 0x25CDD4 清掉守卫之后、于 0x25CE64 才调 CallerIsWrapper,
  所以 fopen 族实际同样无保护。

  对应: container=stat 族 / module=fopen 族 / js=NodeContextifyContextMetrics1
  -> 三项必崩；hook/window/process 不受影响，与用户实测一致。

规避:
  第一次只装 window/process（安全项），紧接着同步读一个文件强制触发 Hook_openat，
  该 hook 的守卫在入口就已置位，于是 GetWrapperRange 在受保护状态下完成初始化，
  s_initialized 变 1；第二次再装 module/container/js，就不会再走 gum_module_load。

安全前提（反汇编确认）:
  EnableAllBypasses @0x25E0E8 分发链是串联的
    w26->0x25E214 Window  w25->0x25E204 MapsFilter(module)
    w24->0x25E1F4 Cmdline(process)  w23->0x25E1DC Container  w22->0x25E1E8 JsList
  每个 Init 仅在其 bool 为 true 时被调用。入口 0x25E120 的 cbz 只是 verbose 日志开关，
  不是幂等守卫，所以必须保证同一 key 不跨两阶段重复传入。
  `hook` 不在分发链内（由 initHook 单独处理），此处传 false 无副作用。
"""
import sys

MARK = "/*NAPCAT_BYPASS_TWOPHASE*/"

OLD = """  }), process.env.NAPCAT_ENABLE_VERBOSE_LOG === "1" && i.nativeExports.setVerbose?.(!0), process.env.NAPCAT_DISABLE_BYPASS !== "1") {
    const W = s.bypass ?? {};
    i.nativeExports.enableAllBypasses?.(W);
  } else"""

NEW = """  }), process.env.NAPCAT_ENABLE_VERBOSE_LOG === "1" && i.nativeExports.setVerbose?.(!0), process.env.NAPCAT_DISABLE_BYPASS !== "1") {
    const W = s.bypass ?? {};
    /*NAPCAT_BYPASS_TWOPHASE*/
    const T = {
        hook: !1,
        window: !1,
        process: !1,
        module: !1,
        container: !1,
        js: !1
      },
      U = {
        ...T,
        window: W.window === !0,
        process: W.process === !0
      },
      Y = {
        ...T,
        module: W.module === !0,
        container: W.container === !0,
        js: W.js === !0
      },
      X = Y.module || Y.container || Y.js;
    if (!X)
      i.nativeExports.enableAllBypasses?.(W);
    else {
      i.nativeExports.enableAllBypasses?.(U);
      try {
        Re.readFileSync("/proc/self/maps");
      } catch {}
      i.nativeExports.enableAllBypasses?.(Y);
    }
  } else"""


def main():
    if len(sys.argv) < 3:
        print("用法: patch-bypass-split.py <in.mjs> <out.mjs>")
        return 1
    src_path, dst_path = sys.argv[1], sys.argv[2]
    with open(src_path, "r", encoding="utf-8", newline="") as f:
        src = f.read()

    if MARK in src:
        print("[!] 补丁已存在，跳过")
        return 0
    n = src.count(OLD)
    if n != 1:
        print(f"[!] 锚点匹配 {n} 次，期望 1 次 —— 拒绝修改")
        return 2

    out = src.replace(OLD, NEW, 1)

    # 必须 newline="\n"：Windows 下 text 模式会把全部 LF 转 CRLF，Linux 上必炸
    with open(dst_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(out)

    assert "\r\n" not in out, "CRLF 污染！"
    print(f"[+] {src_path} -> {dst_path}")
    print(f"    {len(src.encode()):,} 字节 -> {len(out.encode()):,} 字节")
    print(f"    bare_LF={out.count(chr(10))}  CRLF={out.count(chr(13) + chr(10))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
