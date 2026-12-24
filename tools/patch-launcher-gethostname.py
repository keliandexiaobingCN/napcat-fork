#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
patch-launcher-gethostname.py —— 给 libnapcat_launcher.so 加 gethostname hook。

为什么需要：

  DetectionBypass 的 hook 装在 qq 的 --type=utility 子进程（Node/V8）。
  实测确认 Gum 在该进程内工作正常（s_interceptor 非零、所有 g_orig_* 有效、
  gethostname 序言被改写成 ldr x16/br x16），但 QQ 上报给腾讯的「设备名称」
  由 **主进程** 取，utility 的 hook 覆盖不到。

  libnapcat_launcher.so 是主进程唯一被 LD_PRELOAD 的库，所以在这里
  inline hook libc 的 gethostname 才能拦截主进程。

  佐证 QQ 走 gethostname()/uname() 而非读文件：
    proot 把宿主 /proc 直接 bind 进容器（-b /proc），因此
    /proc/sys/kernel/hostname 应读出宿主值「OPPO-R17」；而 QQ 报的是
    「localhost」——那是 proot 对 uname(2) 的伪造值。

做法（最小侵入，不碰 .init_array / .dynamic）：

  1. 第一个 PT_LOAD 的 p_filesz/p_memsz 从 0x41b1 扩到 0x4400
     （0x41b1 之后是纯 0 填充；下一段从 0x1fd88 起，不重叠）
  2. 0x4200 写跳板：保存 -> dlsym("gethostname") -> mprotect -> 写跳转桩
     -> 恢复 -> 执行原构造函数首指令 -> 跳回原函数
  3. 现有构造函数 generate_loadnapcat_js (0x3094) 的首指令改成 B 0x4200
  4. 0x4290 写 hook 实现：把返回值替换成目标主机名

用法:
  python tools/patch-launcher-gethostname.py <in.so> <out.so> [--name ubuntu-pc]
"""
import sys
import struct

CTOR = 0x4200
IMPL = 0x4320
STR_NAME = 0x43C0
STR_FAKE = 0x43D0
PATCH_B = 0x43E0
NEW_FILESZ = 0x4440

ORIG_CTOR = 0x3094
ORIG_SECOND = 0x3098
PLT_DLSYM = 0x2270   # PLT_i = 0x20B0 + i*16, dlsym 是 rela_idx 28
SYS_MPROTECT = 226
DIAG_ADDR = 0x202C0   # .bss 扩展区，放诊断值


# ---------- 编码器 ----------
def stp_pre(rt, rt2, rn, imm7):
    return 0xA9800000 | ((imm7 & 0x7F) << 15) | (rt2 << 10) | (rn << 5) | rt


def ldp_post(rt, rt2, rn, imm7):
    return 0xA8C00000 | ((imm7 & 0x7F) << 15) | (rt2 << 10) | (rn << 5) | rt


def str_off(rt, rn, imm12):
    return 0xF9000000 | (imm12 << 10) | (rn << 5) | rt


def ldr_off(rt, rn, imm12):
    return 0xF9400000 | (imm12 << 10) | (rn << 5) | rt


def ldr_w_off(rt, rn, imm12):
    return 0xB9400000 | (imm12 << 10) | (rn << 5) | rt


def str_w_off(rt, rn, imm12):
    return 0xB9000000 | (imm12 << 10) | (rn << 5) | rt


def ldrb(rt, rn, rm):
    return 0x38606800 | (rm << 16) | (rn << 5) | rt


def strb(rt, rn, rm):
    return 0x38206800 | (rm << 16) | (rn << 5) | rt


def movz(rd, imm16, hw=0):
    return 0xD2800000 | (hw << 21) | ((imm16 & 0xFFFF) << 5) | rd


def movn(rd, imm16, hw=0):
    return 0x12800000 | (hw << 21) | ((imm16 & 0xFFFF) << 5) | rd


def mov_reg(rd, rm):
    return 0xAA0003E0 | (rm << 16) | rd


def adr(rd, pc, target):
    o = target - pc
    return 0x10000000 | ((o & 3) << 29) | (((o >> 2) & 0x7FFFF) << 5) | rd


def adrp(rd, pc, target):
    page = (target - (pc & ~0xFFF)) >> 12
    return 0x90000000 | ((page & 3) << 29) | (((page >> 2) & 0x7FFFF) << 5) | rd


def add_imm(rd, rn, imm):
    return 0x91000000 | ((imm & 0xFFF) << 10) | (rn << 5) | rd


def sub_imm(rd, rn, imm):
    return 0xD1000000 | ((imm & 0xFFF) << 10) | (rn << 5) | rd


def bl(pc, target):
    return 0x94000000 | (((target - pc) >> 2) & 0x03FFFFFF)


def b(pc, target):
    return 0x14000000 | (((target - pc) >> 2) & 0x03FFFFFF)


def cbz(rt, pc, target, is64=True):
    off = (target - pc) >> 2
    return (0xB4000000 if is64 else 0x34000000) | ((off & 0x7FFFF) << 5) | rt


def cbnz(rt, pc, target):
    off = (target - pc) >> 2
    return 0x35000000 | ((off & 0x7FFFF) << 5) | rt


def cmp_reg(rn, rm):
    return 0xEB00001F | (rm << 16) | (rn << 5)


def bcond(pc, target, cond):
    off = (target - pc) >> 2
    return 0x54000000 | ((off & 0x7FFFF) << 5) | cond


def lsr(rd, rn, imm):
    return 0xD3400000 | ((imm & 0x3F) << 16) | (63 << 10) | (rn << 5) | rd


def lsl(rd, rn, imm):
    return 0xD3400000 | (((64 - imm) & 0x3F) << 16) | (((63 - imm) & 0x3F) << 10) | (rn << 5) | rd


def ret(reg=30):
    return 0xD65F0000 | (reg << 5)


def svc():
    return 0xD4000001


COND_HS = 0x2
COND_LS = 0x9


def build_ctor():
    ins = []
    pc = CTOR

    def emit(w):
        nonlocal pc
        ins.append((pc, w))
        pc += 4

    done_idx = []

    emit(stp_pre(29, 30, 31, -8))        # stp x29,x30,[sp,#-0x40]!
    emit(0x910003FD)                     # mov x29,sp
    emit(str_off(19, 31, 2))             # str x19,[sp,#0x10]
    emit(str_off(20, 31, 3))             # str x20,[sp,#0x18]

    emit(adr(1, pc, STR_NAME))           # adr x1, "gethostname"
    emit(movz(0, 0))                     # mov x0,#0 (RTLD_DEFAULT)
    emit(bl(pc, PLT_DLSYM))              # bl dlsym
    # 诊断：存 dlsym 返回值
    emit(adrp(3, pc, 0x20000))
    emit(add_imm(3, 3, DIAG_ADDR & 0xFFF))
    emit(str_off(0, 3, 0))
    c = len(ins); emit(0); done_idx.append((c, 'cbz64', 0))
    emit(mov_reg(19, 0))                 # mov x19,x0

    # Android W^X：不能同时 RWX，先改 RW
    emit(lsr(0, 19, 12))                 # lsr x0,x19,#12
    emit(lsl(0, 0, 12))                  # lsl x0,x0,#12
    emit(movz(1, 0x1000))                # mov x1,#0x1000
    emit(movz(2, 3))                     # mov x2,#3  (PROT_READ|PROT_WRITE)
    emit(movz(8, SYS_MPROTECT))          # mov x8,#226
    emit(svc())                          # svc #0
    # 诊断：存 mprotect(RW) 返回值
    emit(adrp(3, pc, 0x20000))
    emit(add_imm(3, 3, (DIAG_ADDR + 8) & 0xFFF))
    emit(str_off(0, 3, 0))
    c = len(ins); emit(0); done_idx.append((c, 'cbnz32', 0))

    emit(adr(1, pc, PATCH_B))            # adr x1, patch
    emit(ldr_w_off(2, 1, 0))             # ldr w2,[x1]
    emit(str_w_off(2, 19, 0))            # str w2,[x19]
    emit(ldr_w_off(2, 1, 1))             # ldr w2,[x1,#4]
    emit(str_w_off(2, 19, 1))            # str w2,[x19,#4]
    emit(adrp(2, pc, IMPL))              # adrp x2, impl
    emit(add_imm(2, 2, IMPL & 0xFFF))    # add x2,x2,#lo12
    emit(str_off(2, 19, 1))              # str x2,[x19,#8]

    # 恢复 RX
    emit(lsr(0, 19, 12))                 # lsr x0,x19,#12
    emit(lsl(0, 0, 12))                  # lsl x0,x0,#12
    emit(movz(1, 0x1000))                # mov x1,#0x1000
    emit(movz(2, 5))                     # mov x2,#5  (PROT_READ|PROT_EXEC)
    emit(movz(8, SYS_MPROTECT))          # mov x8,#226
    emit(svc())                          # svc #0
    # 诊断：存 mprotect(RX) 返回值
    emit(adrp(3, pc, 0x20000))
    emit(add_imm(3, 3, (DIAG_ADDR + 16) & 0xFFF))
    emit(str_off(0, 3, 0))

    done_addr = pc
    emit(ldr_off(19, 31, 2))             # ldr x19,[sp,#0x10]
    emit(ldr_off(20, 31, 3))             # ldr x20,[sp,#0x18]
    emit(ldp_post(29, 30, 31, 8))        # ldp x29,x30,[sp],#0x40
    emit(0xA9BD7BFD)                     # stp x29,x30,[sp,#-0x30]!  (原指令)
    emit(b(pc, ORIG_SECOND))             # b 0x3098

    # 回填
    for idx, kind, _ in done_idx:
        va = ins[idx][0]
        ins[idx] = (va, cbz(0, va, done_addr, True) if kind == 'cbz64' else cbnz(0, va, done_addr))
    return ins


def build_impl(fake_len):
    """gethostname(char *name, size_t len)"""
    ins = []
    pc = IMPL

    def emit(w):
        nonlocal pc
        ins.append((pc, w))
        pc += 4

    fail_idx = []
    c = len(ins); emit(0); fail_idx.append((c, 1))     # cbz x1, fail
    c = len(ins); emit(0); fail_idx.append((c, 0))     # cbz x0, fail

    emit(adr(2, pc, STR_FAKE))           # adr x2, fake
    emit(movz(3, fake_len))              # mov x3,#len
    emit(sub_imm(4, 1, 1))               # sub x4,x1,#1
    emit(cmp_reg(3, 4))                  # cmp x3,x4
    ls_idx = len(ins); emit(0)           # b.ls ok
    emit(mov_reg(3, 4))                  # mov x3,x4
    ok_addr = pc
    ins[ls_idx] = (ins[ls_idx][0], bcond(ins[ls_idx][0], ok_addr, COND_LS))

    emit(movz(5, 0))                     # mov x5,#0
    loop_addr = pc
    emit(cmp_reg(5, 3))                  # cmp x5,x3
    hs_idx = len(ins); emit(0)           # b.hs done
    emit(ldrb(6, 2, 5))                  # ldrb w6,[x2,x5]
    emit(strb(6, 0, 5))                  # strb w6,[x0,x5]
    emit(add_imm(5, 5, 1))               # add x5,x5,#1
    emit(b(pc, loop_addr))               # b loop

    done_addr = pc
    ins[hs_idx] = (ins[hs_idx][0], bcond(ins[hs_idx][0], done_addr, COND_HS))

    emit(strb(31, 0, 3))                 # strb wzr,[x0,x3]
    emit(movz(0, 0))                     # mov w0,#0
    emit(ret())                          # ret

    fail_addr = pc
    emit(movn(0, 0))                     # mov w0,#-1
    emit(ret())                          # ret

    for idx, reg in fail_idx:
        va = ins[idx][0]
        ins[idx] = (va, cbz(reg, va, fail_addr, True))
    return ins, fail_addr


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
        raise SystemExit("hostname 太长（<=15 字节）")


    d = bytearray(open(src, "rb").read())

    phoff = struct.unpack_from("<Q", d, 0x20)[0]
    phentsize = struct.unpack_from("<H", d, 0x36)[0]
    phnum = struct.unpack_from("<H", d, 0x38)[0]
    ph0 = None
    for i in range(phnum):
        o = phoff + i * phentsize
        if struct.unpack_from("<I", d, o)[0] == 1:
            ph0 = o
            break
    old_fsz = struct.unpack_from("<Q", d, ph0 + 32)[0]
    if old_fsz != 0x41b1:
        raise SystemExit(f"PT_LOAD#0 filesz 意外: {old_fsz:#x}")
    print(f"PT_LOAD#0 filesz {old_fsz:#x} -> {NEW_FILESZ:#x}")
    struct.pack_into("<Q", d, ph0 + 32, NEW_FILESZ)
    struct.pack_into("<Q", d, ph0 + 40, NEW_FILESZ)

    if any(b != 0 for b in d[0x41b1:NEW_FILESZ]):
        raise SystemExit("代码区不是全 0")

    # 扩展 PT_LOAD#1 的 memsz，给诊断区留空间
    ph1 = None
    for i in range(phnum):
        o = phoff + i * phentsize
        if struct.unpack_from("<I", d, o)[0] == 1 and i > 0:
            ph1 = o
            break
    if ph1 is None:
        raise SystemExit("找不到 PT_LOAD#1")
    old_msz = struct.unpack_from("<Q", d, ph1 + 40)[0]
    struct.pack_into("<Q", d, ph1 + 40, old_msz + 0x120)
    print(f"PT_LOAD#1 memsz {old_msz:#x} -> {old_msz+0x120:#x} (诊断区)")

    ctor = build_ctor()
    for va, w in ctor:
        struct.pack_into("<I", d, va, w)
    print(f"跳板 {CTOR:#x}..{ctor[-1][0]:#x} ({len(ctor)} 条)")

    impl, fail_addr = build_impl(len(name))
    for va, w in impl:
        struct.pack_into("<I", d, va, w)
    print(f"impl {IMPL:#x}..{impl[-1][0]:#x} ({len(impl)} 条, fail@{fail_addr:#x})")

    d[STR_NAME:STR_NAME + 12] = b"gethostname\x00"
    d[STR_FAKE:STR_FAKE + 16] = fake + b"\x00" * (16 - len(fake))
    struct.pack_into("<I", d, PATCH_B, 0x58000050)      # ldr x16,#8
    struct.pack_into("<I", d, PATCH_B + 4, 0xD61F0200)  # br x16

    cur = struct.unpack_from("<I", d, ORIG_CTOR)[0]
    if cur != 0xA9BD7BFD:
        raise SystemExit(f"0x{ORIG_CTOR:x} 原值意外: {cur:#010x}")
    struct.pack_into("<I", d, ORIG_CTOR, b(ORIG_CTOR, CTOR))

    open(dst, "wb").write(d)
    print(f"写出 {dst} ({len(d)} 字节)")



if __name__ == "__main__":
    main()
