import io, sys

path = sys.argv[1] if len(sys.argv) > 1 else 'out/napcat.mjs'
a = int(sys.argv[2]); b = int(sys.argv[3])
lines = io.open(path, encoding='utf-8').read().split('\n')
for i in range(a - 1, min(b, len(lines))):
    print('%6d| %s' % (i + 1, lines[i][:200]))
