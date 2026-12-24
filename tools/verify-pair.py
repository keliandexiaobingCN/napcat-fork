#!/usr/bin/env python3
"""verify-pair.py - confirm a relocated offset really is the same function.

Checks:
  * neighbourhood similarity at several window sizes
  * whether the candidate is the BEST alignment, or whether shifting a few
    instructions gives a markedly better match (would mean it is misaligned)
  * function prologue position relative to the candidate

Usage:
  python verify-pair.py <old.bin> <new.bin> <old_offset> <new_offset> [label]
"""
import struct
import sys

MASK = [
    (0xFC000000, 0x94000000),  # BL
    (0xFC000000, 0x14000000),  # B
    (0xFF000010, 0x54000000),  # B.cond
    (0x7E000000, 0x34000000),  # CBZ/CBNZ
    (0x7E000000, 0x36000000),  # TBZ/TBNZ
    (0x9F000000, 0x10000000),  # ADR
    (0x9F000000, 0x90000000),  # ADRP
    (0x3B000000, 0x18000000),  # LDR literal
    (0x3B000000, 0x98000000),  # LDRSW literal
    (0xFF000000, 0xD8000000),  # PRFM literal
]


def is_pc_rel(w):
    return any((w & m) == v for m, v in MASK)


def sim(old, new, oo, no, half):
    same = total = 0
    for i in range(-half, half, 4):
        o, n = oo + i, no + i
        if o < 0 or n < 0 or o + 4 > len(old) or n + 4 > len(new):
            continue
        ow = struct.unpack_from("<I", old, o)[0]
        nw = struct.unpack_from("<I", new, n)[0]
        if ow in (0, 0xFFFFFFFF) or nw in (0, 0xFFFFFFFF):
            continue
        if is_pc_rel(ow) or is_pc_rel(nw):
            continue
        total += 1
        if ow == nw:
            same += 1
    return (same / total if total else 0.0), same, total


def prologue(buf, off, back=2048):
    best = None
    for p in range(max(0, off - back), off + 1, 4):
        if p + 4 > len(buf):
            break
        w = struct.unpack_from("<I", buf, p)[0]
        if (w & 0xFFC00000) in (0xD1000000, 0xA9000000, 0xA9800000):
            best = p
        elif (w & 0xFFFFF01F) == 0xD503233F:
            best = p
    return best


def main():
    if len(sys.argv) < 5:
        raise SystemExit(__doc__)
    op, np_ = sys.argv[1], sys.argv[2]
    oo = int(sys.argv[3], 16) if sys.argv[3].lower().startswith("0x") else int(sys.argv[3])
    no = int(sys.argv[4], 16) if sys.argv[4].lower().startswith("0x") else int(sys.argv[4])
    label = sys.argv[5] if len(sys.argv) > 5 else ""

    old = open(op, "rb").read()
    new = open(np_, "rb").read()

    print("=" * 70)
    print("PAIR %s   old 0x%X -> new 0x%X  (delta +0x%X)" % (label, oo, no, no - oo))
    print("-" * 70)
    print("  similarity by window size:")
    for half in (64, 256, 1024, 4096, 16384):
        r, s, t = sim(old, new, oo, no, half)
        print("    +/-%6d bytes : %6.2f%%  (%d/%d)" % (half, r * 100, s, t))

    print("  alignment sweep (+/-4096):")
    best = None
    for shift in range(-4096, 4097, 4):
        r, s, t = sim(old, new, oo, no + shift, 512)
        if best is None or r > best[0]:
            best = (r, shift, s, t)
    print("    best shift %+d bytes -> %.2f%% (%d/%d)" % (best[1], best[0] * 100, best[2], best[3]))
    if best[1] == 0:
        print("    OK: candidate is already the best alignment")
    else:
        print("    WARNING: better alignment at new 0x%X (delta +0x%X)"
              % (no + best[1], no + best[1] - oo))

    p_old = prologue(old, oo)
    p_new = prologue(new, no)
    print("  prologue: old=%s  new=%s"
          % (("0x%X (candidate is %s it)" % (p_old, "AT" if p_old == oo else "after"))
             if p_old is not None else "none",
             ("0x%X (candidate is %s it)" % (p_new, "AT" if p_new == no else "after"))
             if p_new is not None else "none"))


if __name__ == "__main__":
    main()