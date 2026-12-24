#!/usr/bin/env python3
"""find-offset.py - relocate a known function from one AArch64 build to another.

Signature model
---------------
PC-relative instructions (BL, B, B.cond, CBZ/CBNZ, TBZ/TBNZ, ADR, ADRP,
LDR-literal, PRFM-literal) encode a delta to the target.  Those deltas change
whenever the binary is recompiled, so they are treated as WILDCARDS.  Every
other word must match exactly.

Search
------
The pattern is split into maximal runs of fixed words ("anchors").  The longest
anchor is searched first; every raw hit is then verified against the whole
pattern.  If no anchor matches at all, the tool falls back to scoring anchors by
neighbourhood similarity, which still usually lands on the right function even
when its body changed.

Usage
-----
  python find-offset.py <old.bin> <new.bin> <offset> [offset ...]

ASCII output on purpose: console codepages mangle non-ASCII.
"""
import struct
import sys

NWORDS = 64       # pattern length: 64 instructions = 256 bytes
CTX = 2048        # neighbourhood used for scoring after a hit


def is_pc_relative(w):
    if (w & 0xFC000000) == 0x94000000:   # BL
        return True
    if (w & 0xFC000000) == 0x14000000:   # B
        return True
    if (w & 0xFF000010) == 0x54000000:   # B.cond
        return True
    if (w & 0x7E000000) == 0x34000000:   # CBZ / CBNZ
        return True
    if (w & 0x7E000000) == 0x36000000:   # TBZ / TBNZ
        return True
    if (w & 0x9F000000) == 0x10000000:   # ADR
        return True
    if (w & 0x9F000000) == 0x90000000:   # ADRP
        return True
    if (w & 0x3B000000) == 0x18000000:   # LDR (literal)
        return True
    if (w & 0x3B000000) == 0x98000000:   # LDRSW (literal)
        return True
    if (w & 0xFF000000) == 0xD8000000:   # PRFM (literal)
        return True
    return False


def build_pattern(buf, off, nwords=NWORDS):
    """Return list of 4-byte chunks, None meaning wildcard."""
    pat = []
    for i in range(nwords):
        p = off + 4 * i
        if p + 4 > len(buf):
            pat.append(None)
            continue
        w = struct.unpack_from("<I", buf, p)[0]
        if w == 0 or w == 0xFFFFFFFF or is_pc_relative(w):
            pat.append(None)
        else:
            pat.append(bytes(buf[p:p + 4]))
    return pat


def anchors(pat):
    """Maximal runs of fixed words: list of (start_word, end_word_exclusive)."""
    runs = []
    i = 0
    while i < len(pat):
        if pat[i] is None:
            i += 1
            continue
        j = i
        while j < len(pat) and pat[j] is not None:
            j += 1
        runs.append((i, j))
        i = j
    return runs


def find_all(hay, needle):
    out = []
    i = hay.find(needle)
    while i != -1:
        out.append(i)
        i = hay.find(needle, i + 1)
    return out


def verify(new, pat, base):
    """Exact check of every fixed word at candidate base offset."""
    for i, chunk in enumerate(pat):
        if chunk is None:
            continue
        p = base + 4 * i
        if p + 4 > len(new):
            return False
        if bytes(new[p:p + 4]) != chunk:
            return False
    return True


def score(old, new, old_off, new_off):
    same = total = 0
    for i in range(-(CTX // 2), CTX // 2, 4):
        o, n = old_off + i, new_off + i
        if o < 0 or n < 0 or o + 4 > len(old) or n + 4 > len(new):
            continue
        ow = struct.unpack_from("<I", old, o)[0]
        nw = struct.unpack_from("<I", new, n)[0]
        if ow in (0, 0xFFFFFFFF) or nw in (0, 0xFFFFFFFF):
            continue
        if is_pc_relative(ow) or is_pc_relative(nw):
            continue
        total += 1
        if ow == nw:
            same += 1
    return same, total, (same / total if total else 0.0)


def has_prologue(buf, off, back=1024):
    lo = max(0, off - back)
    best = None
    for p in range(lo, off + 1, 4):
        if p + 4 > len(buf):
            break
        w = struct.unpack_from("<I", buf, p)[0]
        if (w & 0xFFC00000) == 0xD1000000:
            best = p
        elif (w & 0xFFC00000) == 0xA9800000:
            best = p
        elif (w & 0xFFFFF01F) == 0xD503233F:
            best = p
    return best


def main():
    if len(sys.argv) < 4:
        raise SystemExit(__doc__)
    old_path, new_path = sys.argv[1], sys.argv[2]
    offs = [int(x, 16) if x.lower().startswith("0x") else int(x)
            for x in sys.argv[3:]]

    old = open(old_path, "rb").read()
    new = open(new_path, "rb").read()
    print("old: %s (%d bytes)" % (old_path, len(old)))
    print("new: %s (%d bytes)" % (new_path, len(new)))

    for off in offs:
        print("\n" + "=" * 74)
        print("OLD offset 0x%X" % off)
        pat = build_pattern(old, off)
        runs = anchors(pat)
        if not runs:
            print("  no fixed words at all in %d-word window" % NWORDS)
            continue
        fixed = sum(e - s for s, e in runs)
        print("  pattern: %d words, %d fixed (%d%%), %d anchor runs"
              % (len(pat), fixed, 100 * fixed // len(pat), len(runs)))
        for (s, e) in runs:
            print("    anchor words[%d:%d]  (+0x%X)  %d words = %d bytes"
                  % (s, e, 4 * s, e - s, 4 * (e - s)))

        runs_sorted = sorted(runs, key=lambda r: r[1] - r[0], reverse=True)
        exact = []
        for (s, e) in runs_sorted:
            needle = b"".join(pat[s:e])
            hits = find_all(new, needle)
            if not hits:
                continue
            print("  anchor +0x%-4X : %d raw hit(s)" % (4 * s, len(hits)))
            for h in hits:
                base = h - 4 * s
                if base < 0:
                    continue
                if verify(new, pat, base):
                    exact.append(base)
            if exact:
                break

        if exact:
            exact = sorted(set(exact))
            print("  exact pattern matches: %d" % len(exact))
            best = None
            for b in exact:
                s, t, r = score(old, new, off, b)
                print("    -> 0x%-9X  neighbourhood sim %.1f%% (%d/%d)"
                      % (b, r * 100, s, t))
                if best is None or r > best[0]:
                    best = (r, b)
            print("  RESULT 0x%X -> 0x%X  (sim %.1f%%)"
                  % (off, best[1], best[0] * 100))
            print("  TABLE ENTRY: %X" % best[1])
        else:
            print("  no exact match; falling back to anchor scoring")
            cands = {}
            for (s, e) in runs_sorted[:4]:
                needle = b"".join(pat[s:e])
                for h in find_all(new, needle)[:200]:
                    base = h - 4 * s
                    if base < 0:
                        continue
                    sc = score(old, new, off, base)
                    if base not in cands or sc[2] > cands[base][2]:
                        cands[base] = sc
            ranked = sorted(cands.items(), key=lambda kv: kv[1][2], reverse=True)
            if not ranked:
                print("  nothing found")
                continue
            for b, sc in ranked[:5]:
                print("    0x%-9X sim %.1f%% (%d/%d)  prologue@%s"
                      % (b, sc[2] * 100, sc[0], sc[1],
                         ("0x%X" % has_prologue(new, b))
                         if has_prologue(new, b) is not None else "none"))
            print("  RESULT (low confidence) 0x%X -> 0x%X" % (off, ranked[0][0]))


if __name__ == "__main__":
    main()