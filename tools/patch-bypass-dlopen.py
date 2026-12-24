#!/usr/bin/env python3
"""
修复 napi2native 的 bypass 崩溃：把 GetWrapperRange 内部的 gum_module_load 调用
改指向 gum_process_find_module_by_name，绕开 dlopen 重入。

背景（全部经反汇编确认）：
  GetWrapperRange @0x246420 首次调用时 s_initialized=0，走慢路径：
    0x246494 bl pthread_mutex_lock   -> 取锁 0x9E9A88
    0x2464E8 bl gum_module_load("wrapper.node")   <-- 这里会 dlopen
    0x2464F4 bl gum_module_get_range
    0x246574 strb s_initialized=1    -> 锁释放前才置位
    0x246580 bl pthread_mutex_unlock

  gum_module_load @0x265340 实质是:
    0x265358 bl dlopen(path, 1)
    0x26536C b  gum_process_find_module_by_name   (成功后取模块对象)
  失败路径 0x265370 bl dlerror / 0x265394 bl g_set_error。

  dlopen 内部会调用 stat/openat/fopen/fgets/fclose/gethostname/popen，
  而这些正是 container/module/js 三个 bypass 安装的 hook。
  在 hook 里做 dlopen => 动态链接器重入 => 再次进入 GetWrapperRange
  => pthread_mutex_lock 非递归锁自死锁。

  wrapper.node 运行时必然已加载，直接按名字查询等价且不触发 dlopen。

用法:
    python tools/patch-bypass-dlopen.py <in.node> <out.node>
"""
import struct
import sys

BL_CALL = 0x2464E8          # 待改写指令：bl gum_module_load
OLD_TARGET = 0x241EF0       # bl 桩 -> GOT 0x9E5788 -> dlopen（经 gum_module_load）
NEW_TARGET = 0x265D70       # gum_process_find_module_by_name
OLD_WORD = 0x97FFEE82       # 原指令字，必须逐字节匹配才动手


def encode_bl(pc, target):
    delta = target - pc
    if not (-(1 << 27) <= delta < (1 << 27)):
        sys.exit(f"FAIL: bl out of range (delta={delta:#x})")
    if delta & 3:
        sys.exit(f"FAIL: target not 4-byte aligned ({target:#x})")
    return 0x94000000 | ((delta >> 2) & 0x03FFFFFF)


def main():
    src, dst = sys.argv[1], sys.argv[2]
    blob = bytearray(open(src, "rb").read())
    orig = bytes(blob)

    cur = struct.unpack_from("<I", blob, BL_CALL)[0]
    if cur != OLD_WORD:
        sys.exit(
            f"FAIL: 0x{BL_CALL:08X} 期望 0x{OLD_WORD:08X}，实际 0x{cur:08X}，"
            "文件版本不匹配，拒绝打补丁"
        )

    new_word = encode_bl(BL_CALL, NEW_TARGET)
    struct.pack_into("<I", blob, BL_CALL, new_word)

    # 自检：新指令必须能被反解回目标地址
    back = BL_CALL + (((new_word & 0x03FFFFFF) << 2) ^ (1 << 27) if new_word & (1 << 25) else (new_word & 0x03FFFFFF) << 2)
    # 更稳妥的符号扩展实现
    imm = new_word & 0x03FFFFFF
    if imm & 0x02000000:
        imm -= 0x04000000
    back = BL_CALL + (imm << 2)
    if back != NEW_TARGET:
        sys.exit(f"FAIL: 编码自检失败，反解得 0x{back:08X}")

    # 全局唯一性检查：只允许这一处改动，且总长度不变
    if len(blob) != len(orig):
        sys.exit("FAIL: 文件长度发生变化")
    diff = [i for i in range(len(orig)) if orig[i] != blob[i]]
    if len(diff) != 4:
        sys.exit(f"FAIL: 期望恰好 4 字节变化，实际 {len(diff)}")

    open(dst, "wb").write(bytes(blob))

    print(f"patched   : 0x{BL_CALL:08X}")
    print(f"  before  : 0x{OLD_WORD:08X}  (bl gum_module_load -> dlopen)")
    print(f"  after   : 0x{new_word:08X}  (bl gum_process_find_module_by_name)")
    print(f"  bytes   : {orig[BL_CALL:BL_CALL+4].hex()} -> {bytes(blob[BL_CALL:BL_CALL+4]).hex()}")
    print(f"  size    : {len(blob)} (unchanged)")
    print(f"  written : {dst}")


if __name__ == "__main__":
    main()
