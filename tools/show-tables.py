import io, sys

path = sys.argv[1] if len(sys.argv) > 1 else 'out/napcat.mjs'
src = io.open(path, encoding='utf-8').read()
lines = src.split('\n')

def dump(tag, a, b):
    print('=== %s (lines %d-%d) ===' % (tag, a, b))
    for i in range(a - 1, min(b, len(lines))):
        print('%6d| %s' % (i + 1, lines[i][:160]))
    print()

dump('SG table1 head', 12405, 12422)
dump('QAe table2 head', 82323, 82340)
