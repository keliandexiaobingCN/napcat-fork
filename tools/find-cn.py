#!/usr/bin/env python3
"""find-cn.py - search a binary for Chinese message strings (UTF-16LE / UTF-8).

Only used to learn WHICH component emits a user-facing message: an integrity
check in QQ itself, or something else.  Read-only string extraction.

Usage: python find-cn.py <binary> [keyword ...]
"""
import re
import sys

DEFAULT_KW = ["外挂", "第三方", "异常", "安全", "风险", "非官方", "检测", "违规", "封禁", "登录环境"]


def scan(path, keywords, ctx=48):
    raw = open(path, "rb").read()
    out = []
    # UTF-16LE: Chinese chars are 2 bytes with high byte 0x4E-0x9F
    for kw in keywords:
        for enc in ("utf-16-le", "utf-8"):
            try:
                needle = kw.encode(enc)
            except Exception:
                continue
            start = 0
            while True:
                i = raw.find(needle, start)
                if i == -1:
                    break
                lo = max(0, i - ctx)
                hi = min(len(raw), i + len(needle) + ctx)
                chunk = raw[lo:hi]
                # decode loosely, keep printable CJK/ascii
                try:
                    text = chunk.decode(enc, "replace")
                except Exception:
                    text = ""
                text = "".join(ch if (ch.isprintable() or ch in "\uFFFD") else "." for ch in text)
                out.append((enc, kw, i, text))
                start = i + 1
    return out


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    path = sys.argv[1]
    kws = sys.argv[2:] or DEFAULT_KW
    hits = scan(path, kws)
    print("%s: %d raw hits" % (path.split("/")[-1], len(hits)))

    # dedup by (kw, page-ish bucket) to keep output short
    seen = set()
    shown = 0
    for enc, kw, off, text in hits:
        key = (kw, off >> 6)
        if key in seen:
            continue
        seen.add(key)
        if shown >= 60:
            print("  ... (truncated)")
            break
        print("  [%s] 0x%-8X %s" % (enc, off, text.replace("\uFFFD", "?")))
        shown += 1


if __name__ == "__main__":
    main()