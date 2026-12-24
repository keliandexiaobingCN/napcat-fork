#!/usr/bin/env python3
"""Minimal .deb (ar) extractor: pull members and optionally untar a member's entries.

Usage:
  extract-deb.py <deb> --list
  extract-deb.py <deb> --member data.tar.xz -o out.bin
  extract-deb.py <deb> --untar data.tar.xz --paths ./opt/QQ/resources/app/wrapper.node -d outdir

No external deps; pure stdlib (tarfile handles xz).
"""
import sys, os, tarfile, io, argparse

MAGIC = b"!<arch>\n"


def parse_ar(buf):
    if not buf.startswith(MAGIC):
        raise SystemExit("not an ar archive")
    off = len(MAGIC)
    n = len(buf)
    while off + 60 <= n:
        hdr = buf[off:off + 60]
        name = hdr[0:16].decode("latin-1").strip()
        # GNU long names: "//" table + "/123" refs
        try:
            size = int(hdr[48:58].decode("latin-1").strip())
        except ValueError:
            break
        data_off = off + 60
        data = buf[data_off:data_off + size]
        if name.startswith("#1/"):
            want = int(name[3:])
            real = data[:want].decode("latin-1").strip()
            data = data[want:]
            yield real, data
        elif name in ("/", "//", "/SYM64/"):
            if name == "//":
                yield "//", data
        else:
            if name.endswith("/"):
                name = name[:-1]
            yield name, data
        off = data_off + size + (size & 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("deb")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--member")
    ap.add_argument("-o", "--out")
    ap.add_argument("--untar")
    ap.add_argument("--paths", nargs="*")
    ap.add_argument("-d", "--dir", default=".")
    a = ap.parse_args()

    with open(a.deb, "rb") as f:
        buf = f.read()

    # first pass: build long-name table
    longnames = b""
    members = []
    for name, data in parse_ar(buf):
        if name == "//":
            longnames = data
        else:
            members.append((name, data))

    if a.list:
        for name, data in members:
            print(f"{len(data):>12}  {name}")
        return

    def resolve(name):
        # "/123" -> longnames[123 : 123+\n]
        if name.startswith("/") and name[1:].isdigit():
            i = int(name[1:])
            end = longnames.find(b"\n", i)
            raw = longnames[i:end if end >= 0 else len(longnames)]
            return raw.decode("latin-1").strip()
        return name

    for name, data in members:
        rn = resolve(name)
        if a.member and rn == a.member:
            out = a.out or os.path.basename(rn)
            with open(out, "wb") as f:
                f.write(data)
            print(f"wrote {out} ({len(data)} bytes)")
            return
        if a.untar and rn == a.untar:
            tf = tarfile.open(fileobj=io.BytesIO(data), mode="r:*")
            for m in tf.getmembers():
                if not a.paths:
                    print(m.name, m.size)
                    continue
                # normalize entry name to start with ./ when comparing
                for p in a.paths:
                    if m.name == p or m.name.lstrip("./") == p.lstrip("./") or m.name.endswith(p):
                        dest = os.path.join(a.dir, os.path.basename(m.name))
                        fobj = tf.extractfile(m)
                        if fobj:
                            with open(dest, "wb") as f:
                                f.write(fobj.read())
                            print(f"wrote {dest} ({m.size} bytes)  <- {m.name}")
                        break
            return

    raise SystemExit("member not found")


if __name__ == "__main__":
    main()
